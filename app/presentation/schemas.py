"""Define the public v1 wire models used to generate the contract artifacts.

These models carry plain-text messages and structured API fields, excluding provider
payloads, prompts, reasoning, HTML, and executable UI.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer

from app.domain.visitor_context import Presentation, PublicPath, VisitorContext

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import GetJsonSchemaHandler
    from pydantic.json_schema import JsonSchemaValue

    from app.domain.conversation import AnswerDetails, Message

SCHEMA_VERSION: Literal["1"] = "1"


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ImageOut(_Out):
    """Describe a storefront image with its URL, dimensions, and alternative text."""

    url: str = Field(description="Absolute https URL on the storefront origin.")
    width: int
    height: int
    alt: str


class PriceOut(_Out):
    """Describe a verified storefront price in USD with display text and verification time."""

    amount: str = Field(description='Decimal string, e.g. "14.99".', examples=["14.99"])
    currency: Literal["USD"]
    display: str = Field(description='Customer-facing format, e.g. "US$14,99".')
    note: str = Field(description="Local-currency explanation; show it next to the price.")
    tax_note: str
    verified_at: datetime = Field(description="When the storefront price was last confirmed.")


class ProductOut(_Out):
    """Describe a storefront product and its optional image, price, and affiliate details."""

    id: str = Field(description="Authoritative storefront product id (slug).")
    name: str
    summary: str
    age_range: str
    url: str = Field(description="Product page on the storefront (allowlisted).")
    purchase_url: str = Field(
        description="Storefront purchase section; checkout itself stays in the store's flow."
    )
    image: ImageOut | None
    price: PriceOut | None = Field(
        description="null when the price cannot be confirmed as current."
    )
    kind: Literal["core", "affiliate"] = Field(
        default="core", description="Product ownership (since1.5); legacy cards default to core."
    )
    format: str | None = Field(default=None, description="Published format, if known (since1.5).")
    disclosure: str | None = Field(
        default=None, description="Published affiliate disclosure, if applicable (since1.5)."
    )


class ResourceOut(_Out):
    """Describe a resource associated with a storefront product."""

    id: str = Field(description='"<product_id>/<resource_id>".')
    product_id: str
    title: str
    pages: int | None
    description: str
    image: ImageOut | None


class LinkOut(_Out):
    """Provide a labeled link that can accompany an assistant message."""

    id: str
    label: str
    url: str


class SourceOut(_Out):
    """Identify a source cited by the assistant."""

    id: str
    title: str
    url: str


Notice = Literal[
    "answer_replaced", "payment_data_refused", "contact_data_redacted", "language_unsupported"
]
Locale = Literal["es", "en"]
CONTRACT_REVISION = "1.8"


class MessageOut(_Out):
    """Represent a conversation message with plain text and optional answer details."""

    id: str
    role: Literal["user", "assistant"]
    content: str = Field(
        description='Plain text; may contain **bold** and "- " list lines. Render as text, never as HTML. '
        "Independently useful without the fields below."
    )
    created_at: datetime
    products: list[ProductOut] = Field(default_factory=list)
    resources: list[ResourceOut] = Field(default_factory=list)
    links: list[LinkOut] = Field(default_factory=list)
    sources: list[SourceOut] = Field(default_factory=list)
    follow_ups: list[str] = Field(
        default_factory=list, description="Optional suggested next questions."
    )
    notices: list[Notice] = Field(default_factory=list)
    language: Locale = Field(
        default="es", description="Language of `content` (since 1.1). Use it as the lang attribute."
    )

    blocks: list[dict[str, Any]] | None = Field(
        default=None,
        description="Ordered typed blocks (since 1.7); present only on `message.completed` when the "
        "request sent `X-Assistant-Blocks: 1` and the server enabled them. Each item follows "
        "`contracts/blocks.schema.json`; the legacy fields above stay populated (dual write). Render "
        "an unknown `type` as nothing.",
    )

    @model_serializer(mode="wrap")
    def _omit_absent_blocks(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if data.get("blocks") is None:
            data.pop("blocks", None)
        return data

    @classmethod
    def __get_pydantic_json_schema__(  # type: ignore[override]
        cls, core_schema: dict[str, Any], handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        """Describe the model itself, not the serializer's bare dict."""
        # The serializer above only drops an absent `blocks`; describe the model, not a bare dict.
        return handler({k: v for k, v in core_schema.items() if k != "serialization"})

    @classmethod
    def of(cls, message: Message, blocks: Sequence[dict[str, Any]] | None = None) -> MessageOut:
        """Convert a domain message and its answer details to the public wire format."""
        d: AnswerDetails = message.details
        return cls(
            id=message.id,
            role=message.role.value,
            content=message.content,
            created_at=message.created_at,
            products=[
                ProductOut(
                    id=p.id,
                    name=p.name,
                    summary=p.summary,
                    age_range=p.age_range,
                    url=p.url,
                    purchase_url=p.purchase_url,
                    image=ImageOut(**asdict(p.image)) if p.image else None,
                    price=PriceOut(
                        amount=p.price.amount,
                        currency="USD",
                        display=p.price.display,
                        note=p.price.note,
                        tax_note=p.price.tax_note,
                        verified_at=p.price.verified_at,
                    )
                    if p.price
                    else None,
                    kind=p.kind,
                    format=p.format,
                    disclosure=p.disclosure,
                )
                for p in d.products
            ],
            resources=[
                ResourceOut(
                    id=r.id,
                    product_id=r.product_id,
                    title=r.title,
                    pages=r.pages,
                    description=r.description,
                    image=ImageOut(**asdict(r.image)) if r.image else None,
                )
                for r in d.resources
            ],
            links=[LinkOut(id=link.id, label=link.label, url=link.url) for link in d.links],
            sources=[SourceOut(id=s.id, title=s.title, url=s.url) for s in d.sources],
            follow_ups=list(d.follow_ups),
            notices=[n.value for n in d.notices],
            language="en" if d.language == "en" else "es",
            blocks=list(blocks) if blocks is not None else None,
        )


Availability = Literal["available", "unavailable"]
UnavailableReason = Literal["assistant_disabled", "catalog_unavailable", "budget_exhausted"]


class AvailabilityOut(_Out):
    """Report whether the assistant accepts new questions and why it may be unavailable."""

    status: Availability
    reason: UnavailableReason | None = None


class LimitsOut(_Out):
    """Report the message length limit and daily message allowance."""

    max_message_chars: int
    messages_per_day: int


class CapabilitiesOut(_Out):
    """Say which optional features this server has switched on (since 1.7).

    A client renders only what exists: it hides a control whose capability is false and never
    fakes one. Every member is false until its feature ships and its flag is on.
    """

    blocks: bool = Field(description="`blocks` are returned when `X-Assistant-Blocks: 1` is sent.")
    progress: bool = Field(
        description="`run.progress` events are streamed when `X-Assistant-Progress: 1` is sent."
    )
    memory: bool = Field(description="The visitor-memory endpoints exist (opt-in; off by default).")
    feedback: bool = Field(description="The feedback endpoint exists; hide thumbs when false.")
    web: bool = Field(description="Live web evidence beyond the catalog is available.")


class SessionOut(_Out):
    """Return session state with conversation history, availability, limits, and starters."""

    schema_version: Literal["1"] = SCHEMA_VERSION
    csrf_token: str = Field(
        description="Send as X-CSRF-Token on every mutation. Keep in memory only."
    )
    expires_at: datetime = Field(
        description="Sliding: extended by each question and each session open."
    )
    created: bool = Field(description="True when this call created a new session.")
    messages: list[MessageOut] = Field(description="Stored history, oldest first (bounded).")
    availability: AvailabilityOut
    limits: LimitsOut
    starters: list[str] = Field(
        default_factory=list,
        description="Up to 4 opening questions from approved catalog topics, in the requested locale (since 1.1).",
    )
    capabilities: CapabilitiesOut = Field(
        default_factory=lambda: CapabilitiesOut(
            blocks=False, progress=False, memory=False, feedback=False, web=False
        ),
        description="Optional features switched on for this server (since 1.7).",
    )
    contract_revision: str = Field(
        default=CONTRACT_REVISION, description="Additive revision within v1."
    )


class SessionIn(BaseModel):
    """Carry the optional interface locale for opening a session."""

    model_config = ConfigDict(extra="forbid")
    locale: Locale | None = Field(
        default=None, description="Interface language; a preference, not an order."
    )


Page = Literal["home", "product", "support"]


class VisitorContextIn(BaseModel):
    """Carry optional public route and presentation hints from the storefront."""

    model_config = ConfigDict(extra="forbid")
    opened_path: PublicPath | None = Field(
        default=None,
        description="Allowlisted public route where the panel opened (since1.3); no query, fragment or post-purchase route.",
    )
    current_path: PublicPath | None = Field(
        default=None, description="Current allowlisted public route at send time (since1.3)."
    )
    presentation: Presentation | None = Field(
        default=None, description="UI presentation hint; never a theme or instruction (since1.3)."
    )

    def to_domain(self) -> VisitorContext | None:
        """Convert supplied hints to domain context or return None when all hints are absent."""
        context = VisitorContext(self.opened_path, self.current_path, self.presentation)
        return None if context.empty else context


class MessageIn(BaseModel):
    """Carry the visitor's question and optional storefront and language preferences."""

    model_config = ConfigDict(extra="forbid")
    content: Annotated[str, Field(min_length=1, max_length=2000)]
    page: Page | None = Field(
        default=None, description="Storefront page the visitor is on, if embedded."
    )
    locale: Locale | None = Field(
        default=None,
        description="Interface language (since1.1). The answer language follows the message and the "
        "conversation; the locale only breaks ties.",
    )
    context: VisitorContextIn | None = Field(
        default=None,
        description="Optional untrusted UI hints (since1.3); not catalog evidence or instructions. Never include URL parameters, identifying data or HTML.",
    )
    response_language: Literal["es"] | None = Field(
        default=None,
        description='Optional Spanish-native response policy (since1.4). "es" selects Spanish regardless '
        "of input language, locale or history; explicit requests for another reply language get a "
        "Spanish-only local notice. Omit/null to preserve legacy ES/EN behavior.",
    )

    def visitor_context(self) -> VisitorContext | None:
        """Return the supplied storefront context as a domain value when present."""
        return self.context.to_domain() if self.context else None


class ErrorBody(_Out):
    """Describe an API error with a code, retryability, and request ID."""

    code: str
    message: str = Field(description="English, for developers; localize from `code`.")
    retryable: bool
    request_id: str


class ErrorOut(_Out):
    """Wrap error details in the standard v1 response envelope."""

    error: ErrorBody


class ProblemOut(_Out):
    """RFC 9457 problem details, served only to clients that send `Accept: application/problem+json` (since 1.8)."""

    type: str = Field(
        pattern=r"^urn:pequeverso:error:[a-z_]+$",
        description="`urn:pequeverso:error:<code>`; an opaque stable identifier, not a link.",
    )
    title: str = Field(description="Fixed English title per code, never request-specific.")
    status: int = Field(description="The HTTP status of the response.")
    detail: str = Field(description="English, for developers; same text as `error.message`.")
    instance: str = Field(pattern=r"^urn:request:.+$", description="`urn:request:<request_id>`.")
    code: str = Field(description="Same value as `error.code`; the stable switch key.")
    retryable: bool
