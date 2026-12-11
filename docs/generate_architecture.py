#!/usr/bin/env python3
"""Render assets/architecture.png with Graphviz (dot), splines=ortho.

Four clusters in a left-to-right row. Each arrow goes through a label node
so the words occupy their own gap. The PNG is about 16:10.
"""

import subprocess
from pathlib import Path

from PIL import Image
import diagrams

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "architecture.png"
RES = Path(diagrams.__file__).resolve().parent.parent / "resources"
ICON_DIR = Path("/tmp/ab-arch-icons")

SOURCES = {
    "user": RES / "aws/general/user.png",
    "agent": RES / "onprem/client/user.png",
    "cli": RES / "onprem/client/client.png",
    "mcp": RES / "onprem/client/users.png",
    "github": RES / "onprem/vcs/github.png",
    "k8s": RES / "k8s/k8s.png",
    "docker": RES / "onprem/container/docker.png",
    "vercel": RES / "programming/framework/vercel.png",
    "stripe": RES / "saas/payment/stripe.png",
    "slack": RES / "saas/chat/slack.png",
    "lambda": RES / "aws/compute/lambda.png",
    "dynamodb": RES / "aws/database/dynamodb.png",
    "s3": RES / "aws/storage/simple-storage-service-s3.png",
    "kms": RES / "aws/security/key-management-service.png",
    "sts": RES / "aws/security/identity-and-access-management-iam-aws-sts.png",
    "iam": RES / "aws/security/identity-and-access-management-iam-role.png",
    "apis": RES / "aws/general/general.png",
}


def prepare_icons():
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    missing = [name for name, path in SOURCES.items() if not path.exists()]
    if missing:
        raise SystemExit("missing icons: " + ", ".join(missing))
    paths = {}
    for name, path in SOURCES.items():
        size = 28 if name in {"agent", "cli", "mcp", "github", "k8s", "docker"} else 48
        image = Image.open(path).convert("RGBA")
        canvas = Image.new("RGBA", (size, size), (255, 255, 255, 0))
        image.thumbnail((size - 2, size - 2), Image.Resampling.LANCZOS)
        canvas.paste(image, ((size - image.width) // 2, (size - image.height) // 2), image)
        dest = ICON_DIR / f"{name}.png"
        canvas.save(dest)
        paths[name] = dest
    return paths


def cell(title, subtitle, border, icons):
    images = "".join(
        f'<TD ALIGN="CENTER" BGCOLOR="white"><IMG SRC="{path}"/></TD>' for path in icons
    )
    span = len(icons)
    return f"""<
<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0" BGCOLOR="white">
  <TR><TD>
    <TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="4" COLOR="{border}" BGCOLOR="white" STYLE="ROUNDED">
      <TR>{images}</TR>
      <TR><TD COLSPAN="{span}" ALIGN="CENTER"><FONT POINT-SIZE="15" COLOR="#0f172a"><B>{title}</B></FONT></TD></TR>
      <TR><TD COLSPAN="{span}" ALIGN="CENTER"><FONT POINT-SIZE="11" COLOR="#64748b">{subtitle}</FONT></TD></TR>
    </TABLE>
  </TD></TR>
</TABLE>>"""


def chip(text, color):
    return (
        "<<TABLE BORDER=\"0\" CELLBORDER=\"0\" CELLPADDING=\"1\" BGCOLOR=\"white\">"
        f"<TR><TD><FONT POINT-SIZE=\"14\" COLOR=\"{color}\" FACE=\"DejaVu Sans\"><B>{text}</B></FONT></TD></TR>"
        "</TABLE>>"
    )


def icon(name, title, subtitle, border, icons, *keys):
    return f"    {name} [label={cell(title, subtitle, border, [icons[k] for k in keys])}];"


def lab(name, text, color):
    return f"    {name} [label={chip(text, color)}];"


def hop(src, via, dst, color):
    return (
        f'  {src} -> {via} [arrowhead=none, color="{color}", penwidth=1.6];\n'
        f'  {via} -> {dst} [color="{color}", penwidth=1.6, arrowsize=0.65];'
    )


def box(cid, title, color, fill, line, body):
    return f"""  subgraph cluster_{cid} {{
    label="  {title}";
    labelloc="t"; labeljust="l"; fontsize=15; fontname="DejaVu Sans";
    fontcolor="{color}"; style="rounded,filled"; color="{line}"; fillcolor="{fill}";
    margin=12; penwidth=1.4;
{body}
  }}"""


def main():
    icons = prepare_icons()
    v, o, b = "#6d28d9", "#c2410c", "#1d4ed8"
    billing = "\n".join([
        icon("user", "User", "Account owner", "#7c3aed", icons, "user"),
        icon("website", "Website", "Vercel", "#7c3aed", icons, "vercel"),
        icon("stripe", "Stripe", "Checkout", "#7c3aed", icons, "stripe"),
        lab("l1", "1 · Sign up", v),
        lab("l2", "2 · API key", v),
        lab("l4", "4 · Checkout", v),
        lab("l5", "5 · Plan webhook", v),
        ""
    ])
    data = "\n".join([
        icon("ddb", "DynamoDB", "Tenant, session, audit", "#2563eb", icons, "dynamodb"),
        icon("checkpoint", "Checkpoint", "Lambda", "#2563eb", icons, "lambda"),
        icon("kms", "KMS", "Signs the checkpoint", "#2563eb", icons, "kms"),
        icon("s3", "S3", "Checkpoint and export", "#2563eb", icons, "s3"),
        lab("l10", "10 · Audit stream", b),
        lab("l11", "11 · KMS sign", b),
        lab("l12", "12 · Store checkpoint", b),
        ""
    ])
    api = "\n".join([
        icon("callers", "Callers", "Agent, CLI, MCP", "#ea580c", icons, "agent", "cli", "mcp", "github", "k8s", "docker"),
        icon("api", "API", "Lambda", "#ea580c", icons, "lambda"),
        icon("slack", "Slack", "Approval notice", "#ea580c", icons, "slack"),
        lab("l6", "6 · Identity token", o),
        lab("l9", "9 · Approve or deny", o),
        lab("l16", "16 · Mint creds", o),
        lab("l8", "8 · Ask approval", o),
        ""
    ])
    customer = "\n".join([
        icon("sts", "STS", "AssumeRole", "#ea580c", icons, "sts"),
        icon("role", "IAM role", "External ID", "#ea580c", icons, "iam"),
        icon("services", "Customer APIs", "Scoped session", "#ea580c", icons, "apis"),
        lab("l14", "14 · Session policy", o),
        ""
    ])
    # Cross-cluster labels live outside the clusters, in the gutter.
    gutters = "\n".join([
        lab("l3", "3 · Save tenant", v),
        lab("l7", "7 · Tenant data", "#334155"),
        lab("l13", "13 · AssumeRole", o),
        lab("l15", "15 · Brokered call", o),
    ])
    dot = f"""digraph AssumeBound {{
  rankdir=LR;
  splines=ortho;
  pad=0.4;
  nodesep=0.16;
  ranksep=0.7;
  dpi=130;
  bgcolor="white";
  fontname="DejaVu Sans";
  label="AssumeBound Architecture";
  labelloc="t";
  fontsize=28;
  fontcolor="#0f172a";
  node [shape=plain, fontname="DejaVu Sans"];

{box("billing", "Website & billing", v, "#f5f3ff", "#c4b5fd", billing)}
{box("data", "Data plane", b, "#eff6ff", "#93c5fd", data)}
{box("api", "AssumeBound API", o, "#fff7ed", "#fdba74", api)}
{box("customer", "Customer AWS account", o, "#fff7ed", "#fdba74", customer)}
{gutters}

{hop("user", "l1", "website", v)}
{hop("website", "l2", "user", v)}
{hop("website", "l3", "ddb", v)}
{hop("website", "l4", "stripe", v)}
{hop("stripe", "l5", "website", v)}
{hop("callers", "l6", "api", o)}
{hop("api", "l7", "ddb", "#334155")}
{hop("api", "l8", "slack", o)}
{hop("callers", "l9", "api", o)}
{hop("ddb", "l10", "checkpoint", b)}
{hop("checkpoint", "l11", "kms", b)}
{hop("checkpoint", "l12", "s3", b)}
{hop("api", "l13", "sts", o)}
{hop("sts", "l14", "role", o)}
{hop("api", "l15", "services", o)}
{hop("api", "l16", "callers", o)}
}}
"""
    path = Path("/tmp/assumebound-architecture.dot")
    path.write_text(dot)
    subprocess.run(["dot", "-Tpng", str(path), "-o", str(OUT)], check=True)
    image = Image.open(OUT)
    preview = image.copy()
    preview.thumbnail((1200, 800), Image.Resampling.LANCZOS)
    preview.save("/tmp/arch-1200.png")
    print(f"wrote {OUT} {image.size[0]}x{image.size[1]} ratio={image.size[0]/image.size[1]:.2f}")


if __name__ == "__main__":
    main()
