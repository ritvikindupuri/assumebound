#!/usr/bin/env python3
"""Build docs/assumebound_Technical_Documentation.pdf from the current tree.

There was no markup source for the previous PDF. This script is that source.
It follows the earlier section order and drops payment handling and call caps.
"""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assumebound_Technical_Documentation.pdf"
ARCH = ROOT / "assets" / "architecture.png"

NAVY = colors.HexColor("#1e3a5f")
RULE = colors.HexColor("#cbd5e1")
ZEBRA = colors.HexColor("#f8fafc")
MUTED = colors.HexColor("#475569")


def styles():
    s = {}
    s["cover_kicker"] = ParagraphStyle(
        "cover_kicker", fontName="Times-Bold", fontSize=11, leading=14,
        alignment=TA_CENTER, textColor=NAVY, spaceAfter=8,
    )
    s["cover_title"] = ParagraphStyle(
        "cover_title", fontName="Times-Bold", fontSize=26, leading=30,
        alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"), spaceAfter=8,
    )
    s["cover_sub"] = ParagraphStyle(
        "cover_sub", fontName="Times-Italic", fontSize=12, leading=16,
        alignment=TA_CENTER, textColor=MUTED, spaceAfter=6,
    )
    s["h1"] = ParagraphStyle(
        "h1", fontName="Times-Bold", fontSize=14, leading=18,
        textColor=NAVY, spaceBefore=14, spaceAfter=8,
    )
    s["h2"] = ParagraphStyle(
        "h2", fontName="Times-Bold", fontSize=12, leading=15,
        textColor=colors.HexColor("#1e293b"), spaceBefore=10, spaceAfter=6,
    )
    s["body"] = ParagraphStyle(
        "body", fontName="Times-Roman", fontSize=10, leading=13,
        alignment=TA_JUSTIFY, spaceAfter=8,
    )
    s["bullet"] = ParagraphStyle(
        "bullet", fontName="Times-Roman", fontSize=10, leading=13, leftIndent=8,
    )
    s["caption"] = ParagraphStyle(
        "caption", fontName="Times-Italic", fontSize=9, leading=12,
        alignment=TA_CENTER, textColor=MUTED, spaceBefore=4, spaceAfter=10,
    )
    s["footer"] = ParagraphStyle(
        "footer", fontName="Times-Roman", fontSize=8, alignment=TA_CENTER, textColor=MUTED,
    )
    s["th"] = ParagraphStyle(
        "th", fontName="Times-Bold", fontSize=8, leading=10, textColor=colors.white,
    )
    s["td"] = ParagraphStyle(
        "td", fontName="Times-Roman", fontSize=8, leading=10,
    )
    s["toc1"] = ParagraphStyle(
        "toc1", fontName="Times-Roman", fontSize=11, leading=16, leftIndent=0,
    )
    s["toc2"] = ParagraphStyle(
        "toc2", fontName="Times-Roman", fontSize=10, leading=14, leftIndent=16,
    )
    return s


S = styles()


def heading(text, level, key):
    style = S["h1"] if level == 0 else S["h2"]
    paragraph = Paragraph(text, style)
    paragraph.toc_level = level
    paragraph.toc_key = key
    paragraph.toc_text = text
    return paragraph


def body(text):
    return Paragraph(text, S["body"])


def bullets(items):
    flow = []
    for item in items:
        flow.append(Paragraph(f"•  {item}", S["bullet"]))
        flow.append(Spacer(1, 2))
    flow.append(Spacer(1, 6))
    return flow


def grid(headers, rows, widths):
    data = [[Paragraph(cell, S["th"]) for cell in headers]]
    for row in rows:
        data.append([Paragraph(cell, S["td"]) for cell in row])
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("BACKGROUND", (0, 1), (-1, -1), ZEBRA),
        ("GRID", (0, 0), (-1, -1), 0.3, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


class TechDoc(BaseDocTemplate):
    def __init__(self, path):
        super().__init__(
            str(path),
            pagesize=letter,
            title="assumebound Technical Documentation",
            author="Ritvik Indupuri",
        )
        frame = Frame(
            0.75 * inch, 0.7 * inch, letter[0] - 1.5 * inch, letter[1] - 1.35 * inch,
            id="normal",
        )
        self.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=self._page)])

    def _page(self, canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.4)
        canvas.line(0.75 * inch, 0.5 * inch, letter[0] - 0.75 * inch, 0.5 * inch)
        canvas.setFont("Times-Roman", 8)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(letter[0] / 2, 0.32 * inch, str(doc.page))
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if not hasattr(flowable, "toc_level"):
            return
        key = flowable.toc_key
        self.canv.bookmarkPage(key)
        self.canv.addOutlineEntry(flowable.toc_text, key, level=flowable.toc_level, closed=False)
        self.notify("TOCEntry", (flowable.toc_level, flowable.toc_text, self.page, key))


def story():
    wide = 7.0 * inch
    flow = []

    flow.append(Spacer(1, 1.6 * inch))
    flow.append(Paragraph("assumebound", S["cover_kicker"]))
    flow.append(Paragraph("Scoped AWS Access for AI Agents", S["cover_title"]))
    flow.append(Paragraph(
        "A Lambda API that turns a structured request into a short-lived IAM session policy, with approvals and an audit chain.",
        S["cover_sub"],
    ))
    flow.append(Spacer(1, 0.4 * inch))
    flow.append(Paragraph("Technical Documentation", S["cover_kicker"]))
    flow.append(Spacer(1, 0.2 * inch))
    flow.append(Paragraph("Ritvik Indupuri", S["cover_sub"]))
    flow.append(PageBreak())

    flow.append(heading("Abstract", 0, "abstract"))
    flow.append(body(
        "assumebound is an AWS SAM application written in Python. An agent or CI job presents an identity token and a structured request: which AWS services and actions, on which ARNs, for how many seconds. The API checks the request, compiles it into an IAM session policy, and asks STS to assume the tenant role with that policy attached. It can hand the temporary keys back (mint mode) or keep them server-side and make AWS calls for the agent (brokered mode). Optional human approval and a hash-chained audit log sit around that path. A CLI, an MCP server with two tools, and a Next.js site for signup, a customer role, and API keys complete the repository."
    ))
    flow.append(body(
        "This document describes the source at the cited revision, including what does not yet work. The policy compiler and the hashing helpers are implemented and tested. The credential issuance path stops at a validation error in this revision, and the approval, laptop, sandbox, and Kubernetes identity paths each have a defect or missing wiring. Section 11 lists them with the reason. A reader should treat Sections 2 to 10 as the behavior in the source and Section 11 as the current state."
    ))
    flow.append(heading("Document scope", 1, "scope"))
    flow.extend(bullets([
        "The API surface and the tenant record.",
        "Identity verification methods and the policy compiler rules.",
        "Credential issuance, the two credential modes, and approvals.",
        "The audit hash chain and KMS checkpoints.",
        "The CLI, MCP server, website, and SAM template.",
        "Tests, and the known defects in this revision.",
    ]))
    flow.append(heading("Contents", 1, "contents"))
    toc = TableOfContents()
    toc.levelStyles = [S["toc1"], S["toc2"]]
    flow.append(toc)
    flow.append(PageBreak())

    flow.append(heading("1 System overview", 0, "s1"))
    flow.append(body(
        "A request reaches one Lambda function. It is checked against the tenant and the caller identity, compiled into a session policy, optionally held for approval, and sent to STS. Every step writes to the audit chain. The website shares tables with the API but does not call the broker routes."
    ))
    flow.append(body(
        "Figure 1 is generated by docs/generate_architecture.py with Graphviz (dot, orthogonal splines) from the AWS, GitHub, Slack, Vercel, Kubernetes, and Docker icons shipped with the diagrams package. Agents, the CLI, and the MCP client use generic client icons. The fourteen labels below are the arrow labels in that figure."
    ))
    image_h = wide * (1303 / 3108)
    flow.append(Image(str(ARCH), width=wide, height=image_h))
    flow.append(Paragraph("Figure 1. AssumeBound architecture.", S["caption"]))
    steps = [
        "Sign up",
        "API key",
        "Save tenant",
        "Identity token",
        "Tenant data",
        "Ask approval",
        "Approve or deny",
        "Audit stream",
        "KMS sign",
        "Store checkpoint",
        "AssumeRole",
        "Session policy",
        "Brokered call",
        "Mint creds",
    ]
    flow.append(ListFlowable(
        [ListItem(Paragraph(step, S["bullet"]), leftIndent=12) for step in steps],
        bulletType="1",
        start="1",
        leftIndent=18,
        bulletFontName="Times-Roman",
        bulletFontSize=10,
    ))
    flow.append(Spacer(1, 8))

    flow.append(heading("2 API surface", 0, "s2"))
    flow.append(body(
        "The API is one Lambda function (api.handler, Python 3.12 on arm64, 512 MB, 30-second timeout) behind a Function URL, using AWS Lambda Powertools for routing, logging, and tracing. The Function URL has AuthType NONE and allows any origin for GET and POST. The handler does not read an Authorization header."
    ))
    flow.append(grid(
        ["Route", "What it does", "Caller proof"],
        [
            ["POST /v1/credentials", "Verifies the identity token, compiles the policy, applies approval rules, assumes the tenant role, and stores a session.", "Identity token"],
            ["POST /v1/actions", "Runs one AWS API call for a stored session.", "Session ID only"],
            ["POST /v1/approvals/{id}/approve", "Marks a pending approval as approved and records the approver name from the body.", "Approval ID only"],
            ["POST /v1/approvals/{id}/deny", "Marks a pending approval as denied.", "Approval ID only"],
            ["GET /v1/audit/export", "Writes a tenant audit range to S3 and returns the s3 path.", "None"],
            ["GET /v1/health", "Returns status and a timestamp.", "None"],
        ],
        [1.9 * inch, 3.5 * inch, 1.6 * inch],
    ))
    flow.append(Spacer(1, 8))
    flow.append(heading("2.1 Order of checks on POST /v1/credentials", 1, "s2.1"))
    flow.append(grid(
        ["Step", "Check"],
        [
            ["1", "Parse the body into a typed request (tenant_id, identity_token, policy_request, optional source_identity and approval_token). identity_type defaults to github_actions. metadata is passed to identity verification."],
            ["2", "Load the tenant from DynamoDB. A missing tenant is HTTP 400."],
            ["3", "Verify the identity token for the requested identity_type and derive a source identity string."],
            ["4", "Compile the policy and hash it. If the tenant requires approval and no approval token was given, create an approval and return approval_required."],
            ["5", "If an approval token was given, require an approved, unexpired row whose stored hash matches the hash of the policy summary."],
            ["6", "Assume the role, store the session, write the audit entry, and return the session id, expiry, and credential mode. Mint mode also returns the temporary keys."],
        ],
        [0.6 * inch, 6.4 * inch],
    ))
    flow.append(Spacer(1, 8))

    flow.append(heading("3 Tenants", 0, "s3"))
    flow.append(body(
        "A tenant is one DynamoDB item that names the AWS role to assume and the rules around that role. The website creates the account and the tenant record. The broker reads the tenant when a caller asks for a session. Nothing in the handler caps how many sessions or calls a tenant may make."
    ))
    flow.append(heading("3.1 Signup", 1, "s3.1"))
    flow.append(body(
        "POST /api/auth/signup takes name, email, and password. It refuses a duplicate email, creates a customer, sets a session_id cookie, and returns a csrf_token. The same handler allows 5 attempts per 15 minutes per IP. POST /api/auth/login does the same cookie and token exchange. POST /api/auth/logout clears the session. GET /api/auth/me returns the current customer. Password reset is POST /api/auth/request-reset and POST /api/auth/reset-password. No page in website/src/pages calls those two routes."
    ))
    flow.append(heading("3.2 External ID and role ARN", 1, "s3.2"))
    flow.append(body(
        "The dashboard shows tenant.external_id with a copy control and a CloudFormation launch link. The role ARN box is displayed, and saving is PUT /api/dashboard/tenant with aws_account_id, role_arn, and identity_issuers. If the customer has no tenant yet, that PUT creates one and generates the external ID."
    ))
    flow.append(body(
        "examples/customer-onboarding.yaml is the role the customer deploys. The ExternalId parameter is at least 32 characters and is marked NoEcho. The trust policy allows the AssumeBound account only when sts:ExternalId matches. The attached policy denies every action and then allows sts:GetCallerIdentity, iam:GetUser, and iam:GetRole. Session permissions come from the compiled session policy, not from that deny."
    ))
    flow.append(heading("3.3 API keys", 1, "s3.3"))
    flow.append(body(
        "POST /api/dashboard/api-keys with a name returns the plaintext api_key once. The list rows show the name, when it was created, and whether it is revoked. DELETE with api_key_id revokes a key. The dashboard page creates and lists keys. It does not call DELETE itself. The broker routes do not read these keys."
    ))
    flow.append(heading("3.4 Fields the broker loads", 1, "s3.4"))
    flow.append(grid(
        ["Field", "Meaning"],
        [
            ["tenant_id, name", "Key and display name."],
            ["role_arn, external_id", "Role to assume, and the ExternalId sent with every AssumeRole call."],
            ["credential_mode", "brokered_call (default) or mint_credentials."],
            ["allowed_identity_types", "Loaded into the tenant object. No handler code compares it to the request."],
            ["max_session_duration", "Default 3,600 seconds. The model bounds it to 900 through 43,200. STS duration is the smaller of this value and the request TTL."],
            ["require_approval, slack_webhook_url", "Turn on the approval gate and, when the URL is set, POST the request to Slack."],
            ["created_at, updated_at, metadata", "Timestamps, plus a JSON string of extra metadata. The handler does not read a call cap from metadata."],
        ],
        [2.2 * inch, 4.8 * inch],
    ))
    flow.append(Spacer(1, 8))

    flow.append(heading("4 Identity verification", 0, "s4"))
    flow.append(body(
        "IdentityVerifier picks a method from identity_type in the request body. Each method returns a claims dictionary. A source identity string such as github_actions:owner/repo:actor is built from it and sent as the STS SourceIdentity, cut to 64 characters."
    ))
    flow.append(grid(
        ["Method", "What the code does"],
        [
            ["github_actions", "Accepts the issuer https://token.actions.githubusercontent.com. OIDC verification lives in src/auth/oidc.py."],
            ["kubernetes", "Needs metadata.issuer_url. Source identity is kubernetes:namespace:service_account."],
            ["sandbox_jwt", "Needs metadata.parent_session_id. Source identity is sandbox:parent_session_id:sandbox_id."],
            ["laptop_agent", "LaptopAuthenticator issues an HS256 token with a 300-second lifetime. The GitHub login helper builds the authorize URL and keeps exchange state in process memory. No broker route calls that helper."],
        ],
        [1.4 * inch, 5.6 * inch],
    ))
    flow.append(Spacer(1, 6))
    flow.append(body(
        "The URL checks used while fetching a JWKS reject non-HTTPS URLs, localhost, link-local addresses, and private ranges."
    ))

    flow.append(heading("5 Policy compiler", 0, "s5"))
    flow.append(body(
        "Callers never send IAM JSON. They send a list of services with actions and a list of resources with ARNs, and the compiler builds Allow statements from those pairs."
    ))
    flow.append(grid(
        ["Rule", "Detail"],
        [
            ["Service allow list", "Fifteen services: s3, dynamodb, ec2, lambda, sqs, sns, cloudwatch, logs, secretsmanager, ssm, rds, ecs, ecr, elasticache, and kinesis."],
            ["Actions", "A wildcard is allowed only as the last character. The service:action form must have exactly two parts."],
            ["ARNs", "Must start with arn:aws:. Strings containing ${ or #{ are rejected. A wildcard is rejected when the resource segment is *, the ARN has fewer than six colon-separated parts, or it contains more than one *."],
            ["TTL", "900 to 43,200 seconds, checked in the request model and again in the compiler. Default 3,600."],
            ["Conditions", "Only nine operators are kept: StringEquals, StringLike, StringNotEquals, DateGreaterThan, DateLessThan, IpAddress, NotIpAddress, ArnLike, ArnEquals. Keys or values with template markers are dropped."],
            ["Size", "The compiled policy must be 2,048 bytes or less."],
            ["Hash", "SHA-256 of the policy as sorted compact JSON."],
        ],
        [1.4 * inch, 5.6 * inch],
    ))
    flow.append(Spacer(1, 6))
    flow.append(body(
        "Nine unit tests exercise a valid policy, several actions, TTL bounds, a disallowed service, ARN injection, and wildcard handling. PolicyCompiler.add_default_deny exists and is not called from assume_role."
    ))

    flow.append(heading("6 Issuing credentials", 0, "s6"))
    flow.append(body(
        "CredentialBroker.assume_role calls STS AssumeRole on the tenant role with the compiled policy as the session policy. The duration is the smaller of the request TTL and the tenant maximum. It sends the tenant external ID, session tags AssumeBound, TenantId, and SessionId, and the source identity cut to 64 characters. The session record keeps the policy hash, identity claims, expiry, and mode. DynamoDB expires it through a ttl attribute. session_id is secrets.token_urlsafe(32)."
    ))
    flow.append(grid(
        ["Mode", "What the handler returns"],
        [
            ["brokered_call", "The response carries the session id, expiry, and credential_mode. The keys are not copied onto the stored session and are not in the HTTP body."],
            ["mint_credentials", "The response also carries AccessKeyId, SecretAccessKey, SessionToken, and Expiration, and the same JSON is stored on the session item."],
        ],
        [1.5 * inch, 5.5 * inch],
    ))
    flow.append(Spacer(1, 6))
    flow.append(body(
        "POST /v1/actions checks that credential_mode is brokered_call, that the session already has a credentials dict, and that expires_at is in the future. Because assume_role fills credentials only for mint_credentials, a session created by the current credentials route has nothing for the brokered route to use. When credentials are present, the handler builds a boto3 client, converts the action from PascalCase to snake_case (GetObject becomes get_object), rejects parameter strings that contain ${ or #{, and strips ResponseMetadata."
    ))

    flow.append(heading("7 Approvals", 0, "s7"))
    flow.append(body(
        "When a tenant has require_approval set, a request without an approval token creates an approval item with a 300-second lifetime and returns its id and expiry. approval_id is token_urlsafe(32). If the tenant has a Slack webhook, a message is posted with the tenant name, a truncated session id, the action count, the resource count, the approval id, and the request hash. A failure to post is ignored. The payload has no buttons."
    ))
    flow.append(body(
        "The approve and deny routes change a pending item and record the name the caller supplies. They do not check who the caller is. The agent retries POST /v1/credentials with that id as approval_token. check_approval then requires an approved, unexpired item. The stored hash is the hash of the policy summary. The credentials handler passes the hash of the compiled policy. Those two values are not the same hash, so an approved retry does not match."
    ))

    flow.append(heading("8 Audit log", 0, "s8"))
    flow.append(body(
        "Each event becomes one item in the audit table. Its hash is the SHA-256 of the previous hash for that tenant joined with the SHA-256 of the canonical entry fields. A first entry uses 64 zero characters as the previous hash. Event types written by the API are session_created, brokered_call, approval_requested, approval_granted, and approval_denied. The table has a stream and a tenant-timestamp-index."
    ))
    flow.append(grid(
        ["Piece", "What the code does"],
        [
            ["verify_chain", "Reads a tenant's entries in time order and recomputes each previous-hash link and entry hash."],
            ["create_checkpoint", "Signs the checkpoint JSON with KMS Sign (RSASSA_PKCS1_V1_5_SHA_256) and writes checkpoints/{tenant}/{id}.json to the audit bucket."],
            ["audit_checkpoint.py", "Stream handler. The template sets a batch of 100 and a 60-second window."],
            ["AuditLogVerifier", "Offline check in src/audit/verifier.py. The API does not call it. verify_export rebuilds the hashed fields with a datetime timestamp."],
            ["export_audit_log", "Writes a date range to exports/{tenant}/{id}.json. Missing tenant_id is HTTP 400."],
        ],
        [1.6 * inch, 5.4 * inch],
    ))
    flow.append(Spacer(1, 6))
    flow.append(body(
        "A brokered call writes its parameter dictionary into the audit metadata. The last hash is cached on the logger instance, so two concurrent Lambda environments can fork the chain for one tenant."
    ))

    flow.append(heading("9 CLI, MCP server, and website", 0, "s9"))
    flow.append(heading("9.1 CLI", 1, "s9.1"))
    flow.append(body(
        "cli/assumebound is a single Python file using argparse and requests. Its commands are assume-role, call, approve, deny, and export. Each sends one request to the API URL given with --api-url. It prints the JSON body. It sends no API key."
    ))
    flow.append(heading("9.2 MCP server", 1, "s9.2"))
    flow.append(body(
        "mcp/server.py is a stdio MCP server with two tools. grant_access posts to /v1/credentials and returns a plain-text summary or the approval id. brokered_action posts to /v1/actions. The API URL comes from ASSUMEBOUND_API_URL (default http://localhost:8080). The tool input has no field for an approval token."
    ))
    flow.append(heading("9.3 Website", 1, "s9.3"))
    flow.append(body(
        "website/ is a Next.js 14 app. Its pages are a landing page, an interactive demo of the prompt-injection story, signup, login, and a dashboard. Its API routes cover signup, login, logout, the current user, password reset, tenant configuration, and API key creation. Signup and login set a session cookie and return a CSRF token."
    ))
    flow.append(body(
        "Every route imports helpers from website/src/lib, and that directory is not in the repository. The root .gitignore has a lib/ entry, which excludes it. The site therefore cannot be built from a fresh clone. Deploy notes in DEPLOY.md name Vercel as the target."
    ))

    flow.append(heading("10 Deployment", 0, "s10"))
    flow.append(body(
        "template.yaml defines eight DynamoDB tables (on-demand capacity, SSE on), an S3 bucket, a KMS key, two functions, and one IAM role. Customers, API keys, rate-limits, and verification tokens belong to the website. Only the tenants table has point-in-time recovery. The template has no parameters."
    ))
    flow.append(grid(
        ["Resource", "Settings"],
        [
            ["Tables", "tenants, sessions (tenant-index on tenant_id and created_at, customer-index, TTL), audit-log (stream, tenant-timestamp-index), approvals (TTL), customers, api-keys, rate-limits (TTL), verification-tokens (TTL)."],
            ["Audit bucket", "assumebound-audit-{account}, SSE-KMS, public access blocked, versioning on, expiry after 2,555 days."],
            ["KMS key", "One key and the alias alias/assumebound-audit. The key policy delegates to IAM. No key spec or key usage is set. The role may Sign, Verify, DescribeKey, and GetPublicKey."],
            ["Functions", "ApiHandler (Function URL) and AuditCheckpointHandler (stream batch of 100, 60-second window)."],
            ["Role", "DynamoDB read and write, including Scan, on the tables and their indexes; S3 Get and Put on the audit bucket; the KMS actions above; and sts:AssumeRole on any resource."],
        ],
        [1.3 * inch, 5.7 * inch],
    ))
    flow.append(Spacer(1, 8))
    flow.append(body(
        "The usual deploy is sam build, then sam deploy --guided. A caller then posts to the Function URL path /v1/credentials. examples/github-actions.yaml posts to /assume-role, which the handler does not register."
    ))

    flow.append(heading("11 Tests and known defects", 0, "s11"))
    flow.append(heading("11.1 Tests", 1, "s11.1"))
    flow.append(body(
        "docs/RESULTS.md records a local run of python3 -m pytest with coverage of src. Twenty-six tests were collected. Twenty-six passed. None failed. The run took 2.77 seconds and reported 49 warnings. Line coverage across src is 40 percent (1,073 statements, 641 missed). The policy compiler tests and the crypto helpers are the well-covered parts. src/api.py is not imported by the remaining suite, so that module is 0 percent in this run. HTML coverage was written to htmlcov/, which is gitignored."
    ))
    flow.append(heading("11.2 Defects found by reading the code", 1, "s11.2"))
    flow.append(body(
        "These follow from the source and from docs/TECHNICAL.md. This review did not deploy the stack."
    ))
    flow.append(grid(
        ["Area", "Finding"],
        [
            ["Issuance", "assume_role builds the Session with identity_type \"unknown\", which is not in the IdentityType enum. Validation fails after STS returns, the handler answers 500, and no session is stored."],
            ["Brokered mode", "Keys are stored on the session only in mint mode, and make_brokered_call requires brokered_call mode plus a credentials dict. A session from the current credentials route cannot complete a brokered call."],
            ["Approval check", "The stored hash covers the policy summary. check_approval is given the hash of the compiled policy. They do not match, so an approved retry is rejected."],
            ["Audit verifier", "AuditLogVerifier passes a datetime into the hash input for timestamp. The writer hashes a different timestamp shape, so verify_export fails the hash comparison on a real export."],
            ["Approval control", "The approve and deny routes do not authenticate the caller. The approval id is returned to the requesting agent."],
            ["Tenant binding", "allowed_identity_types is never checked. No code ties a GitHub repository to a tenant. Isolation rests on the role trust policy and the external ID."],
            ["Open export", "GET /v1/audit/export needs no proof of identity. A request that omits the dates raises an error that the handler returns as 500."],
            ["Sessions index", "created_at is a Number key on tenant-index, but the session item stores an ISO string. DynamoDB rejects a wrong-typed index key."],
            ["Audit chain", "The last hash is cached per process, so concurrent instances can fork the chain for a tenant."],
            ["KMS checkpoint", "The key is created with no spec or usage, which makes it a symmetric key, and KMS Sign needs an asymmetric one. The role also lacks kms:GenerateDataKey and kms:Decrypt."],
            ["Laptop and sandbox", "The laptop signing key is random per instance, and no route starts the GitHub exchange. Sandbox parent keys are never registered."],
            ["Secrets at rest", "In mint mode the session item stores the temporary keys as JSON. The audit entry for a brokered call stores the call parameters."],
            ["Example workflow", "examples/github-actions.yaml posts to /assume-role. The handler path is /v1/credentials."],
            ["Unused counters", "RATE_LIMIT_MAX_REQUESTS (100) and RATE_LIMIT_WINDOW (60) exist, and the template creates assumebound-rate-limits. src/api.py never reads them."],
        ],
        [1.4 * inch, 5.6 * inch],
    ))
    flow.append(Spacer(1, 8))
    flow.append(body(
        "None of this changes the compiler or the hashing helpers, which behave as the unit tests show. The end-to-end path in Figure 1 has not been shown to work against AWS."
    ))

    flow.append(heading("12 Implementation cross-reference", 0, "s12"))
    flow.append(body(
        "Source reference: assumebound, the tree after payment handling and the monthly call counter were removed. The review covers source and configuration. It does not certify a live deployment."
    ))
    flow.append(grid(
        ["Capability", "Primary implementation"],
        [
            ["Routes and handler", "src/api.py"],
            ["Request and entity models", "src/models.py"],
            ["Policy compiler", "src/broker/policy_compiler.py"],
            ["AssumeRole and brokered calls", "src/broker/credential_broker.py"],
            ["Identity orchestration", "src/auth/identity.py"],
            ["GitHub and Kubernetes OIDC", "src/auth/oidc.py"],
            ["Sandbox and laptop tokens", "src/auth/sandbox.py and src/auth/laptop.py"],
            ["Approvals and Slack", "src/approvals/approval_manager.py"],
            ["Audit log and verifier", "src/audit/audit_log.py and src/audit/verifier.py"],
            ["Checkpoint trigger", "src/audit_checkpoint.py"],
            ["Hashing and ARN helpers", "src/utils/crypto.py and src/utils/config.py"],
            ["Infrastructure", "template.yaml"],
            ["CLI and MCP server", "cli/assumebound and mcp/server.py"],
            ["Website", "website/src/pages and website/vercel.json"],
            ["Tests", "tests/unit and tests/integration"],
            ["This document", "docs/generate_technical_pdf.py"],
        ],
        [2.4 * inch, 4.6 * inch],
    ))
    return flow


def main():
    if not ARCH.exists():
        raise SystemExit(f"missing architecture image: {ARCH}")
    doc = TechDoc(OUT)
    doc.multiBuild(story())
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
