"""MCP registration for the Master Admission System (stdio transport).

This module only wires tools to the business logic in mcp_server.tools.*. Each tool's input
schema is generated from the same Pydantic model the business logic validates with, so the
schema the client sees and the validation applied are always the same. Tool descriptions
live in tool_descriptions.py.

Run:  python -m mcp_server.server
"""
from __future__ import annotations

import inspect
import json
import logging
import sys
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from . import tool_descriptions as d
from .errors import AdmissionError
from .tools import application_tracking as at
from .tools.documents import ReadDocumentInput, read_document
from .tools.eligibility import EligibilityInput, check_eligibility
from .tools.profile_extraction import StudentProfileInput, extract_profile
from .tools.program_comparison import ComparisonInput, compare_programs
from .tools.program_details import ProgramDetailsInput, get_program_details
from .tools.program_search import ProgramSearchInput, search_programs
from .tools.readiness import ReadinessInput, check_readiness
from .tools.scholarships import ScholarshipMatchInput, ScholarshipSearchInput, match_scholarships, search_scholarships

# stdout carries the MCP protocol; logs must go to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("master_admission")

mcp = MCPServer(
    name="Master Admission System",
    version="1.2.0",
    instructions=("Tools for Master's admissions: search programs, read program details, normalize student profiles, "
                  "check eligibility, compare programs, find and match scholarships, and track applications. Data comes from a PostgreSQL database "
                  "built from StudyQA; always tell the student to confirm requirements and deadlines on official "
                  "university pages. Status changes marked requires_confirmation need the student's explicit approval "
                  "and a confirmation code."),
    log_level="WARNING",
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def _validation_error(exc: ValidationError) -> dict:
    return {"code": "invalid_input", "message": "Input validation failed.",
            "details": {"errors": [{"field": ".".join(str(x) for x in e["loc"]) or "(input)", "message": e["msg"]}
                                   for e in exc.errors(include_url=False, include_input=False)]}}


def register(name: str, model: type[BaseModel], handler: Callable[[BaseModel], Any], description: str,
             annotations: ToolAnnotations) -> None:
    """Expose handler(model(**args)) as an MCP tool whose parameters are the model's fields."""

    def tool(**kwargs: Any) -> dict[str, Any]:
        try:
            params = model(**kwargs)
            result = handler(params)
        except ValidationError as exc:
            raise ToolError(json.dumps(_validation_error(exc))) from None
        except AdmissionError as exc:
            raise ToolError(json.dumps(exc.to_dict(), default=str)) from None
        except Exception:
            log.exception("tool %s failed", name)  # full traceback to stderr only
            raise ToolError(json.dumps({"code": "internal_error", "message": "Unexpected server error; see server log."})) from None
        return result.model_dump(mode="json") if isinstance(result, BaseModel) else json.loads(json.dumps(result, default=str))

    params = []
    for fname, field in model.model_fields.items():
        default = inspect.Parameter.empty if field.is_required() else field.get_default(call_default_factory=True)
        # constraints (gt, max_length, pattern, ...) live in field.metadata; description is re-attached
        annotation = Annotated[(field.annotation, *field.metadata, Field(description=field.description))]
        params.append(inspect.Parameter(fname, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=annotation))
    tool.__signature__ = inspect.Signature(params, return_annotation=dict[str, Any])
    tool.__name__ = name
    tool.__doc__ = description
    mcp.tool(name=name, description=description, annotations=annotations)(tool)


register("program_search", ProgramSearchInput, search_programs, d.PROGRAM_SEARCH, READ_ONLY)
register("get_program_details", ProgramDetailsInput, get_program_details, d.GET_PROGRAM_DETAILS, READ_ONLY)
register("profile_extraction", StudentProfileInput, extract_profile, d.PROFILE_EXTRACTION, WRITE)
register("eligibility", EligibilityInput, check_eligibility, d.ELIGIBILITY, READ_ONLY)
register("application_readiness", ReadinessInput, check_readiness, d.APPLICATION_READINESS, READ_ONLY)
register("program_comparison", ComparisonInput, compare_programs, d.PROGRAM_COMPARISON, READ_ONLY)
register("scholarship_search", ScholarshipSearchInput, search_scholarships, d.SCHOLARSHIP_SEARCH, READ_ONLY)
register("scholarship_match", ScholarshipMatchInput, match_scholarships, d.SCHOLARSHIP_MATCH, READ_ONLY)
register("read_document", ReadDocumentInput, read_document, d.READ_DOCUMENT, READ_ONLY)
register("create_application", at.CreateApplicationInput, at.create_application, d.CREATE_APPLICATION, WRITE)
register("get_application_status", at.ApplicationRef, at.get_application_status, d.GET_APPLICATION_STATUS, READ_ONLY)
register("update_application_status", at.UpdateStatusInput, at.update_application_status, d.UPDATE_APPLICATION_STATUS, WRITE)
register("confirm_application_action", at.ConfirmActionInput, at.confirm_application_action, d.CONFIRM_APPLICATION_ACTION, WRITE)
register("cancel_application_action", at.CancelActionInput, at.cancel_application_action, d.CANCEL_APPLICATION_ACTION, WRITE)
register("manage_application_documents", at.ManageDocumentsInput, at.manage_application_documents,
         d.MANAGE_APPLICATION_DOCUMENTS, WRITE)
register("get_application_deadlines", at.DeadlinesInput, at.get_application_deadlines, d.GET_APPLICATION_DEADLINES, READ_ONLY)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
