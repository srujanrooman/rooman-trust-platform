"""Permission and system-role catalogue (Step 11 authorization matrix, first cut).

The migration embeds its own frozen copy of this data; a test asserts the seeded database
rows equal this catalogue so drift is caught. Changing it requires a new migration.
"""

from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    "tenant.admin": "Administer tenant settings",
    "user.read": "List members and invitations",
    "user.invite": "Invite members",
    "user.manage": "Suspend, reactivate and remove members",
    "role.read": "List roles and permissions",
    "role.assign": "Assign roles to members",
    "audit.read": "Read audit events",
    "audit.export": "Export audit events",
    "vendor.read": "Read vendors",
    "vendor.manage": "Create and edit vendors",
    "vendor.verify": "Verify vendor onboarding items",
    "vendor.approve": "Approve or reject vendors",
    "vendor.document.upload": "Upload vendor documents",
    "vendor.submit": "Submit own vendor onboarding (external vendor user)",
    "vendor.profile.update": "Update own vendor profile (external vendor user)",
    "contract.read": "Read contracts",
    "contract.create": "Create contracts",
    "contract.edit": "Edit contracts",
    "contract.submit": "Submit contracts for review",
    "contract.approve": "Approve contracts (human only)",
    "contract.send_for_signature": "Send contracts for signature (human only)",
    "contract.terminate": "Terminate contracts",
    "form.build": "Build forms",
    "form.read": "Read forms",
    "form.submit": "Submit forms",
    "vault.item.read_meta": "Read vault item metadata",
    "vault.item.create": "Create vault items",
    "vault.item.reveal": "Reveal vault secrets (grant-based, human only)",
    "vault.item.grant": "Grant vault access",
    "workflow.task.complete": "Complete workflow tasks",
    "ai.job.create": "Request AI jobs",
    "ai.job.read": "Read AI jobs",
    "ai.result.review": "Review AI results (human only)",
    "privacy.request.manage": "Manage privacy requests",
    "integration.manage": "Manage integrations",
}

_READ = [k for k in PERMISSIONS if k.endswith(".read") or k.endswith(".read_meta")]

ROLES: dict[str, tuple[str, list[str]]] = {
    # Tenant admin can do everything except reveal secrets (Vault reveal is grant-based).
    "tenant_admin": (
        "Tenant Admin",
        [k for k in PERMISSIONS if k != "vault.item.reveal"],
    ),
    "compliance_officer": (
        "Compliance Officer",
        [
            "user.read",
            "role.read",
            "audit.read",
            "vendor.read",
            "vendor.verify",
            "contract.read",
            "form.build",
            "form.read",
            "workflow.task.complete",
            "ai.job.create",
            "ai.job.read",
            "ai.result.review",
            "privacy.request.manage",
        ],
    ),
    "procurement_manager": (
        "Procurement Manager",
        [
            "user.read",
            "vendor.read",
            "vendor.manage",
            "vendor.verify",
            "vendor.document.upload",
            "contract.read",
            "contract.create",
            "contract.edit",
            "contract.submit",
            "form.build",
            "form.read",
            "workflow.task.complete",
            "ai.job.create",
            "ai.job.read",
            "ai.result.review",
        ],
    ),
    "contract_approver": (
        "Contract Approver",
        [
            "vendor.read",
            "contract.read",
            "contract.approve",
            "workflow.task.complete",
            "ai.job.read",
            "ai.result.review",
        ],
    ),
    "employee": (
        "Employee",
        ["vendor.read", "contract.read", "form.read", "form.submit", "workflow.task.complete"],
    ),
    "auditor": (
        "Auditor (read-only)",
        sorted({*_READ, "audit.export"}),
    ),
    "external_vendor": (
        "External Vendor",
        [
            "vendor.read",
            "vendor.document.upload",
            "vendor.submit",
            "vendor.profile.update",
            "contract.read",
            "form.submit",
            "workflow.task.complete",
        ],
    ),
}

DEFAULT_INVITE_ROLE = "employee"
ADMIN_ROLE = "tenant_admin"
