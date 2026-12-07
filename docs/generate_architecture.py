#!/usr/bin/env python3
"""Render assets/architecture.png.

Icons are the official artwork shipped with the diagrams package
(AWS Lambda, DynamoDB, S3, KMS, STS, IAM, plus GitHub, Slack, Stripe,
Vercel, Kubernetes, and Docker). Agents, the CLI, and the MCP client use
generic client icons. Coordinates are fixed so boxes, icons, labels, and
orthogonal arrows do not overlap.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import diagrams

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "architecture.png"
RES = Path(diagrams.__file__).resolve().parent.parent / "resources"

ICONS = {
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
}

W, H = 2040, 1180
ICON = 64
NAVY = (30, 41, 59)
MUTED = (71, 85, 105)
INK = (51, 65, 85)


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    path = Path("/usr/share/fonts/truetype/dejavu") / name
    return ImageFont.truetype(str(path), size)


F_TITLE = font(30, True)
F_HEAD = font(16, True)
F_LABEL = font(14, True)
F_SMALL = font(12)


def icon(canvas, key, cx, cy):
    img = Image.open(ICONS[key]).convert("RGBA").resize((ICON, ICON), Image.Resampling.LANCZOS)
    canvas.paste(img, (int(cx - ICON / 2), int(cy - ICON / 2)), img)


def center(draw, text, cx, y, fnt, fill=NAVY):
    box = draw.textbbox((0, 0), text, font=fnt)
    draw.text((cx - (box[2] - box[0]) / 2, y), text, font=fnt, fill=fill)


def label_under(draw, text, cx, cy, fnt=F_LABEL):
    center(draw, text, cx, cy + ICON / 2 + 4, fnt)


def rounded(draw, box, fill, outline):
    draw.rounded_rectangle(box, radius=14, fill=fill, outline=outline, width=2)


def arrow(draw, points, label=None, lx=None, ly=None):
    draw.line(points, fill=INK, width=3)
    x1, y1 = points[-2]
    x2, y2 = points[-1]
    n = 10
    if abs(x2 - x1) >= abs(y2 - y1):
        s = n if x2 > x1 else -n
        head = [(x2, y2), (x2 - s, y2 - n // 2), (x2 - s, y2 + n // 2)]
    else:
        s = n if y2 > y1 else -n
        head = [(x2, y2), (x2 - n // 2, y2 - s), (x2 + n // 2, y2 - s)]
    draw.polygon(head, fill=INK)
    if label and lx is not None:
        center(draw, label, lx, ly, F_SMALL, MUTED)


def main():
    missing = [k for k, p in ICONS.items() if not p.exists()]
    if missing:
        raise SystemExit("missing icons: " + ", ".join(missing))

    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    center(draw, "AssumeBound Architecture", W // 2, 16, F_TITLE)

    # Clusters. Kept clear of every icon and of the arrow corridors.
    rounded(draw, (24, 78, 292, 1108), (248, 250, 252), (203, 213, 225))
    center(draw, "Callers", 158, 88, F_HEAD)

    rounded(draw, (760, 78, 1410, 500), (239, 246, 255), (147, 197, 253))
    center(draw, "AssumeBound data plane", 1085, 88, F_HEAD, (29, 78, 216))

    rounded(draw, (1428, 78, 1996, 300), (245, 243, 255), (196, 181, 253))
    center(draw, "Website", 1712, 88, F_HEAD, (91, 33, 182))

    rounded(draw, (1428, 430, 1996, 860), (255, 247, 237), (253, 186, 116))
    center(draw, "Customer AWS account", 1712, 442, F_HEAD, (154, 52, 18))

    # Callers. A vertical gap around y=590 keeps the request arrow off labels.
    callers = [
        ("agent", 170, "AI agent"),
        ("cli", 310, "CLI"),
        ("mcp", 450, "MCP client"),
        ("github", 730, "GitHub Actions"),
        ("k8s", 870, "Kubernetes"),
        ("docker", 990, "Sandbox"),
    ]
    bus_x = 246
    for key, cy, name in callers:
        icon(canvas, key, 118, cy)
        label_under(draw, name, 118, cy)
        draw.line([(118 + ICON // 2 + 6, cy), (bus_x, cy)], fill=INK, width=3)
    draw.line([(bus_x, callers[0][1]), (bus_x, callers[-1][1])], fill=INK, width=3)

    api = (500, 590)
    icon(canvas, "lambda", *api)
    label_under(draw, "API", *api)
    # Request: bus -> API, through the gap between MCP (ends ~500) and GitHub (starts ~698).
    arrow(draw, [(bus_x, 590), (api[0] - ICON // 2 - 2, 590)], "request", 370, 564)

    slack = (640, 200)
    icon(canvas, "slack", *slack)
    label_under(draw, "Slack", *slack)
    # Approval leaves the top of the API and turns into Slack. Stays left of the data plane.
    arrow(
        draw,
        [(api[0], api[1] - ICON // 2 - 2), (api[0], 200), (slack[0] - ICON // 2 - 2, 200)],
        "approval",
        560,
        146,
    )

    ddb = (880, 210)
    checkpoint = (1090, 210)
    kms = (1300, 210)
    s3 = (1090, 400)
    for key, pos, name in (
        ("dynamodb", ddb, "DynamoDB"),
        ("lambda", checkpoint, "Checkpoint"),
        ("s3", s3, "S3"),
        ("kms", kms, "KMS"),
    ):
        icon(canvas, key, *pos)
        label_under(draw, name, *pos)

    # read/write sits in the open band under the data-plane box (box ends y=500).
    arrow(
        draw,
        [
            (api[0] + ICON // 2 + 4, api[1]),
            (740, api[1]),
            (740, ddb[1]),
            (ddb[0] - ICON // 2 - 2, ddb[1]),
        ],
        "read / write",
        630,
        548,
    )
    arrow(
        draw,
        [(ddb[0] + ICON // 2 + 4, ddb[1]), (checkpoint[0] - ICON // 2 - 2, checkpoint[1])],
        "stream",
        985,
        156,
    )
    arrow(
        draw,
        [(checkpoint[0] + ICON // 2 + 4, checkpoint[1]), (kms[0] - ICON // 2 - 2, kms[1])],
        "sign",
        1195,
        156,
    )
    arrow(
        draw,
        [(checkpoint[0], checkpoint[1] + ICON // 2 + 22), (s3[0], s3[1] - ICON // 2 - 2)],
        "export",
        1165,
        300,
    )

    sts = (1580, 680)
    role = (1840, 680)
    icon(canvas, "sts", *sts)
    label_under(draw, "STS", *sts)
    icon(canvas, "iam", *role)
    label_under(draw, "IAM role", *role)
    # Below the data plane (ends y=500) and above the customer labels.
    arrow(
        draw,
        [
            (api[0] + ICON // 2 + 4, api[1]),
            (560, api[1]),
            (560, sts[1]),
            (sts[0] - ICON // 2 - 2, sts[1]),
        ],
        "AssumeRole + external ID",
        1060,
        648,
    )
    arrow(
        draw,
        [(sts[0] + ICON // 2 + 4, sts[1]), (role[0] - ICON // 2 - 2, role[1])],
        "session policy",
        1710,
        608,
    )

    vercel = (1580, 175)
    stripe = (1840, 175)
    icon(canvas, "vercel", *vercel)
    label_under(draw, "Vercel", *vercel)
    icon(canvas, "stripe", *stripe)
    label_under(draw, "Stripe", *stripe)
    arrow(
        draw,
        [(vercel[0] + ICON // 2 + 4, 160), (stripe[0] - ICON // 2 - 2, 160)],
        "checkout",
        1710,
        114,
    )
    arrow(
        draw,
        [(stripe[0] - ICON // 2 - 4, 196), (vercel[0] + ICON // 2 + 4, 196)],
        "webhook",
        1710,
        214,
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(OUT, "PNG")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
