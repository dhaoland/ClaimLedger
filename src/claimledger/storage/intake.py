import base64
import hashlib
import json
from io import BytesIO
from typing import Annotated, Literal, Self
from uuid import uuid4

from PIL import Image
from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, Field, model_validator

from claimledger.contracts import Contract, RunRejected, SourceLink
from claimledger.evidence import content_hash, normalize_text
from claimledger.execution import Cents
from claimledger.settings import FIXTURES
from claimledger.storage.investigation import epoch
from claimledger.storage.repository import Repository, _lock_case

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Text = Annotated[str, Field(min_length=1, max_length=300)]


class Photo(Contract):
    kind: Literal["photo"]
    image_base64: str = Field(max_length=6_666_668)

    def image(self) -> tuple[str, str]:
        raw = base64.b64decode(self.image_base64, validate=True)
        if len(raw) >= 5_000_000:
            raise ValueError("image_too_large")
        try:
            with Image.open(BytesIO(raw)) as image:
                if image.format not in {"PNG", "JPEG"} or image.width * image.height > 16_000_000:
                    raise ValueError("unsupported_image")
                mime = Image.MIME[image.format]
                image.verify()
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError("invalid_image") from error
        return mime, hashlib.sha256(raw).hexdigest()


class Verification(Contract):
    kind: Literal["human_verified"]
    reviewer: Text
    note: Text
    serial_number: Text


class ImportOrder(Contract):
    case_id: Identifier = Field(default_factory=lambda: "CL-" + uuid4().hex[:12])
    order_id: Identifier
    title: Text
    customer_claim: str = Field(min_length=1, max_length=600)
    channel: Literal["amazon", "shopify", "tiktok_shop"]
    requested_cents: Cents
    paid_cents: Cents
    refunded_cents: Cents = 0
    item_price_cents: Cents
    shipping_cents: Cents = 0
    tax_cents: Cents = 0
    opened_gift_value_cents: Cents = 0
    gift_opened: bool = False
    category: Text
    scenario: Text | None = None
    policy_event_at: AwareDatetime | None = None
    model: Text | None = None
    serial_number: Text | None = None
    batch_code: Text | None = None
    currency: Literal["CNY", "USD", "GBP"] = "CNY"
    visual_form: str | None = None
    warehouse_condition: Literal["buyer_damaged"] | None = None
    sources: list[SourceLink] = Field(default_factory=list, max_length=12)
    attachment: Photo | None = None

    @model_validator(mode="after")
    def balance(self) -> Self:
        if self.refunded_cents > self.paid_cents:
            raise ValueError("refunded_exceeds_paid")
        if self.opened_gift_value_cents and not self.gift_opened:
            raise ValueError("opened_gift_value_requires_opened_gift")
        return self


def order_examples() -> dict:
    examples = json.loads((FIXTURES / "intake.json").read_text(encoding="utf-8"))
    for example in examples.values():
        filename = example.pop("sample_photo", None)
        if filename:
            photo = (FIXTURES / "public-cases" / filename).read_bytes()
            example["attachment"] = {
                "kind": "photo",
                "image_base64": base64.b64encode(photo).decode(),
            }
    return examples


async def archive(
    conn: AsyncConnection[DictRow], case_id: str, submission: Photo | Verification
) -> str:
    if isinstance(submission, Photo):
        mime, digest = submission.image()
        original = f"{mime} SHA-256 {digest}"
        metadata = {"origin": "attachment", "mime": mime, "image_base64": submission.image_base64}
        source = "MEDIA"
    else:
        original = normalize_text(submission.model_dump_json())
        metadata = {"origin": "human_verified"}
        source = "TOOL"
    digest = content_hash(original)
    evidence_id = f"{case_id}-{submission.kind}-{digest[:20]}"
    await conn.execute(
        """INSERT INTO evidence_items
        (evidence_id,case_id,source_type,norm_text_utf8_lf,content_hash,meta_json,seed_version)
        VALUES (%s,%s,%s,%s,%s,%s,3) ON CONFLICT (evidence_id) DO NOTHING""",
        (evidence_id, case_id, source, original, digest, Jsonb(metadata)),
    )
    return evidence_id


async def append_evidence(repo: Repository, case_id: str, submission: Photo | Verification) -> str:
    async with repo.pool.connection() as conn:
        await _lock_case(conn, case_id)
        row = await (
            await conn.execute(
                "SELECT status, external_freeze_flag, active_run_id FROM dispute_cases "
                "WHERE case_id=%s",
                (case_id,),
            )
        ).fetchone()
        assert row
        if row["external_freeze_flag"] or row["status"] not in {"held", "review", "stale"}:
            raise RunRejected("case_not_available")
        if row["status"] == "held" and row["active_run_id"]:
            # Archive the actual held assessment, without making it approvable.
            await conn.execute(
                """
                INSERT INTO case_revisions (revision_id,case_id,run_id,rev_number,policy_epoch,
                    trigger_type,evidence_ids,applied_clauses,proposal_json,visual_checks)
                SELECT %s,t.case_id,t.run_id,
                    (SELECT coalesce(max(rev_number),0)+1 FROM case_revisions WHERE case_id=%s),
                    %s,'investigation',
                    (SELECT coalesce(jsonb_agg(evidence_id ORDER BY evidence_id),'[]')
                     FROM evidence_items WHERE case_id=%s),'[]',
                    jsonb_build_object('status','held','reason',t.detail_json->>'code'),
                    coalesce(t.detail_json->'visual_checks','[]'::jsonb)
                FROM trace_spans t WHERE t.case_id=%s AND t.run_id=%s AND node_name='run.held'
                ORDER BY seq DESC LIMIT 1 ON CONFLICT (run_id) DO NOTHING
            """,
                (uuid4(), case_id, await epoch(conn), case_id, case_id, row["active_run_id"]),
            )
        key = await archive(conn, case_id, submission)
        await conn.execute(
            """UPDATE dispute_cases SET supplement_id=%s, active_run_id=NULL,
            status='stale', hold_reason='evidence_added' WHERE case_id=%s""",
            (key, case_id),
        )
        return key


async def import_case(repo: Repository, data: ImportOrder) -> str:
    facts = data.model_dump(
        mode="json",
        exclude_none=True,
        exclude={
            "case_id",
            "order_id",
            "title",
            "customer_claim",
            "requested_cents",
            "paid_cents",
            "refunded_cents",
            "attachment",
        },
    )
    try:
        async with repo.pool.connection() as conn:
            await conn.execute(
                """INSERT INTO orders(order_id, paid_cents, refunded_cents, items_json,
                        timeline_events,seed_version)
                VALUES (%s,%s,%s,%s,'[]',3)""",
                (data.order_id, data.paid_cents, data.refunded_cents, Jsonb([facts])),
            )
            await conn.execute(
                """INSERT INTO dispute_cases(case_id,order_id,domain_type,title,customer_claim,
                        requested_cents,seed_version)
                VALUES (%s,%s,'goods',%s,%s,%s,3)""",
                (
                    data.case_id,
                    data.order_id,
                    data.title,
                    data.customer_claim,
                    data.requested_cents,
                ),
            )
            if data.attachment:
                key = await archive(conn, data.case_id, data.attachment)
                await conn.execute(
                    "UPDATE dispute_cases SET media_refs=%s WHERE case_id=%s",
                    (Jsonb([key]), data.case_id),
                )
    except UniqueViolation as error:
        raise RunRejected("duplicate_case_or_order") from error
    return data.case_id
