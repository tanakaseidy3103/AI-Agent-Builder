"""Workflow definition schema (format version 1).

A workflow is a directed ACYCLIC graph. Nodes are declarative: their configuration may contain references such as
"{{input.customer.email}}" or "{{nodes.validate.output.count}}", resolved by a path parser (app.workflows.refs), never
by eval. Edges leaving a `condition` node carry source_handle "true" or "false"; any node may have one edge with
source_handle "error", taken only when that node fails (error handling).
"""
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

NODE_ID_RE = r"^[a-z][a-z0-9_]{0,39}$"
COLLECTION_RE = r"^[a-z][a-z0-9_-]{0,39}$"
MAX_NODES = 50
MAX_EDGES = 100


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(_Strict):
    x: float = 0
    y: float = 0


class TriggerConfig(_Strict):
    kind: Literal["manual", "webhook", "schedule"] = "manual"  # only "manual" runs today (see validation)
    input_schema: dict | None = None  # JSON Schema the run input must match


class SkillConfig(_Strict):
    skill: str = Field(min_length=1, max_length=64)  # Skill slug
    version: str | None = Field(default=None, max_length=32)  # pin; None = newest runnable version at run time
    input: Any = Field(default_factory=dict)  # mapping that becomes the Skill's input


class AIConfig(_Strict):
    prompt: str = Field(min_length=1, max_length=8000)
    system: str | None = Field(default=None, max_length=4000)


class TransformConfig(_Strict):
    output: Any  # mapping: the node's output


class ConditionConfig(_Strict):
    left: Any
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains", "not_contains", "exists", "not_exists", "empty",
                "not_empty"]
    right: Any = None


class MockResponse(_Strict):
    status: int = Field(default=200, ge=100, le=599)
    body: Any = None


class HttpConfig(_Strict):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    url: str = Field(min_length=1, max_length=2000)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    mock_response: MockResponse | None = None  # used by TEST runs only, and reported as MOCKED


class DatabaseConfig(_Strict):
    operation: Literal["put", "get", "list", "delete"]
    collection: str = Field(pattern=COLLECTION_RE)
    key: Any = None
    value: Any = None


class NotifyConfig(_Strict):
    channel: Literal["in_app"] = "in_app"  # email/chat channels are not implemented
    recipient: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=4000)


class OutputConfig(_Strict):
    output: Any


class _Node(_Strict):
    id: str = Field(pattern=NODE_ID_RE)
    label: str = Field(default="", max_length=80)
    position: Position = Field(default_factory=Position)


class TriggerNode(_Node):
    type: Literal["trigger"]
    config: TriggerConfig = Field(default_factory=TriggerConfig)


class SkillNode(_Node):
    type: Literal["skill"]
    config: SkillConfig


class AINode(_Node):
    type: Literal["ai"]
    config: AIConfig


class TransformNode(_Node):
    type: Literal["transform"]
    config: TransformConfig


class ConditionNode(_Node):
    type: Literal["condition"]
    config: ConditionConfig


class HttpNode(_Node):
    type: Literal["http"]
    config: HttpConfig


class DatabaseNode(_Node):
    type: Literal["database"]
    config: DatabaseConfig


class NotifyNode(_Node):
    type: Literal["notify"]
    config: NotifyConfig


class OutputNode(_Node):
    type: Literal["output"]
    config: OutputConfig


Node = Annotated[TriggerNode | SkillNode | AINode | TransformNode | ConditionNode | HttpNode | DatabaseNode | NotifyNode
                 | OutputNode, Field(discriminator="type")]


class Edge(_Strict):
    id: str = Field(min_length=1, max_length=80)
    source: str
    target: str
    source_handle: Literal["true", "false", "error"] | None = None


class Definition(_Strict):
    format_version: Literal[1] = 1
    nodes: list[Node] = Field(max_length=MAX_NODES)
    edges: list[Edge] = Field(default_factory=list, max_length=MAX_EDGES)


# What the editor and the AI generator are told about each node type. "status" is honest about what runs.
CATALOG: list[dict] = [
    {"type": "trigger", "label": "Trigger", "group": "Start",
     "description": "Starts the workflow. Manual runs only: webhook and schedule triggers are not implemented.",
     "status": "implemented (manual)"},
    {"type": "skill", "label": "Skill", "group": "AI",
     "description": "Runs a stored Skill version: code Skills in the Docker sandbox (verified only), instruction Skills "
                    "through the model (validated).", "status": "implemented"},
    {"type": "ai", "label": "AI step", "group": "AI",
     "description": "One call to the configured model with a prompt template. Output: {text}. Not an autonomous agent.",
     "status": "implemented"},
    {"type": "transform", "label": "Action: transform data", "group": "Logic",
     "description": "Builds a new object from references to earlier outputs. No code is executed.",
     "status": "implemented"},
    {"type": "condition", "label": "Condition", "group": "Logic",
     "description": "Compares two values and continues on the 'true' or the 'false' branch.", "status": "implemented"},
    {"type": "http", "label": "API request", "group": "Integrations",
     "description": "HTTP call to a host on the administrator's allowlist (WORKFLOW_HTTP_ALLOWLIST). Test runs may use "
                    "a mock response, reported as MOCKED.", "status": "implemented (allowlisted hosts only)"},
    {"type": "database", "label": "Database", "group": "Integrations",
     "description": "Put, get, list or delete JSON records in this workflow's own collections. Test runs use a "
                    "separate test namespace.", "status": "implemented (built-in store)"},
    {"type": "notify", "label": "Notification", "group": "Integrations",
     "description": "In-app notification shown on the Executions page. Email and chat channels are not implemented.",
     "status": "implemented (in-app)"},
    {"type": "output", "label": "Output", "group": "End",
     "description": "The workflow's result.", "status": "implemented"},
]
NOT_IMPLEMENTED = ["loop", "webhook trigger", "schedule trigger", "email/chat notifications"]

SLUG_SAFE = re.compile(r"[^a-z0-9_]+")


def node_id_from(text: str, taken: set[str]) -> str:
    """A valid, unique node id derived from free text (used by the n8n importer and the generator's repair)."""
    base = SLUG_SAFE.sub("_", text.lower()).strip("_")[:30] or "node"
    if not base[0].isalpha():
        base = "n_" + base
    nid, n = base, 2
    while nid in taken:
        nid, n = f"{base}_{n}", n + 1
    taken.add(nid)
    return nid
