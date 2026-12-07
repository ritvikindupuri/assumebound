#!/usr/bin/env python3
"""Render assets/architecture.png.

Official service icons come from the diagrams package. The user, the AI
agent, the CLI, and the MCP client use generic client icons. Every arrow
is numbered. Phrases are 15px and node names are bold 16px. The script
does not write the PNG if a label, icon, or edge overlaps.
"""
from pathlib import Path

import diagrams
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "architecture.png"
RES = Path(diagrams.__file__).resolve().parent.parent / "resources"

ICONS = {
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

W, H = 2920, 1860
ICON = 72
NAVY = (15, 23, 42)
MUTED = (30, 41, 59)
INK = (30, 41, 59)
BLUE = (29, 78, 216)


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)


F_TITLE = font(36, True)
F_HEAD = font(20, True)
F_NODE = font(16, True)
F_EDGE = font(15)
F_NUM = font(13, True)


def hits(a, b, pad=0):
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def line_hits(x0, y0, x1, y1, rect, pad=0):
    rx0, ry0, rx1, ry1 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    if abs(x0 - x1) <= 1:
        if rx0 <= x0 <= rx1:
            lo, hi = sorted((y0, y1))
            return hi > ry0 + 2 and lo < ry1 - 2
        return False
    if abs(y0 - y1) <= 1:
        if ry0 <= y0 <= ry1:
            lo, hi = sorted((x0, x1))
            return hi > rx0 + 2 and lo < rx1 - 2
        return False
    return False


class Scene:
    def __init__(self):
        self.canvas = Image.new("RGB", (W, H), "white")
        self.draw = ImageDraw.Draw(self.canvas)
        self.labels = []
        self.icons = []
        self.lines = []

    def panel(self, box, fill, outline):
        self.draw.rounded_rectangle(box, radius=18, fill=fill, outline=outline, width=3)

    def center(self, value, cx, y, fnt, fill=NAVY):
        b = self.draw.textbbox((0, 0), value, font=fnt)
        x = cx - (b[2] - b[0]) / 2
        self.draw.text((x, y), value, font=fnt, fill=fill)
        self.labels.append((x - 2, y - 2, x + (b[2] - b[0]) + 2, y + (b[3] - b[1]) + 2))

    def icon(self, key, cx, cy, label):
        img = Image.open(ICONS[key]).convert("RGBA").resize((ICON, ICON), Image.Resampling.LANCZOS)
        self.canvas.paste(img, (int(cx - ICON / 2), int(cy - ICON / 2)), img)
        self.icons.append((cx - ICON / 2, cy - ICON / 2, cx + ICON / 2, cy + ICON / 2))
        self.center(label, cx, cy + ICON / 2 + 8, F_NODE)

    def poly(self, pts):
        for a, b in zip(pts, pts[1:]):
            self.draw.line([a, b], fill=INK, width=4)
            self.lines.append((a[0], a[1], b[0], b[1]))
        x1, y1 = pts[-2]
        x2, y2 = pts[-1]
        n = 12
        if abs(x2 - x1) >= abs(y2 - y1):
            s = n if x2 > x1 else -n
            head = [(x2, y2), (x2 - s, y2 - 6), (x2 - s, y2 + 6)]
        else:
            s = n if y2 > y1 else -n
            head = [(x2, y2), (x2 - 6, y2 - s), (x2 + 6, y2 - s)]
        self.draw.polygon(head, fill=INK)

    def tag(self, number, label, x, y):
        self.draw.rounded_rectangle((x, y, x + 24, y + 24), radius=12, fill=BLUE)
        nb = self.draw.textbbox((0, 0), str(number), font=F_NUM)
        self.draw.text(
            (x + 12 - (nb[2] - nb[0]) / 2, y + 11 - (nb[3] - nb[1]) / 2),
            str(number),
            font=F_NUM,
            fill="white",
        )
        tb = self.draw.textbbox((0, 0), label, font=F_EDGE)
        tx = x + 30
        ty = y + 2
        self.draw.text((tx, ty), label, font=F_EDGE, fill=MUTED)
        self.labels.append((x - 2, y - 2, tx + (tb[2] - tb[0]) + 2, y + 26))

    def problems(self):
        found = []
        for i, a in enumerate(self.labels):
            for b in self.labels[i + 1 :]:
                if hits(a, b, 3):
                    found.append(f"labels {fmt(a)} / {fmt(b)}")
            for b in self.icons:
                if hits(a, b, 3):
                    found.append(f"label {fmt(a)} on icon {fmt(b)}")
        for x0, y0, x1, y1 in self.lines:
            for b in self.labels:
                if line_hits(x0, y0, x1, y1, b, 3):
                    found.append(f"line {x0:.0f},{y0:.0f} through label {fmt(b)}")
            for b in self.icons:
                if line_hits(x0, y0, x1, y1, b, 0):
                    found.append(f"line {x0:.0f},{y0:.0f} through icon {fmt(b)}")
        return found


def fmt(b):
    return f"({b[0]:.0f},{b[1]:.0f}-{b[2]:.0f},{b[3]:.0f})"


def main():
    missing = [k for k, p in ICONS.items() if not p.exists()]
    if missing:
        raise SystemExit("missing icons: " + ", ".join(missing))

    s = Scene()
    s.center("AssumeBound Architecture", W / 2, 14, F_TITLE)

    s.panel((16, 68, 2904, 500), (245, 243, 255), (167, 139, 250))
    s.center("Website and billing", 1460, 80, F_HEAD, (91, 33, 182))
    s.panel((16, 524, 400, 1804), (248, 250, 252), (148, 163, 184))
    s.center("Callers", 208, 538, F_HEAD)
    s.panel((620, 524, 1180, 1804), (255, 247, 237), (251, 146, 60))
    s.center("AssumeBound API", 900, 538, F_HEAD, (154, 52, 18))
    s.panel((1260, 524, 2140, 1804), (239, 246, 255), (96, 165, 250))
    s.center("Data plane", 1700, 538, F_HEAD, (29, 78, 216))
    s.panel((2220, 524, 2904, 1804), (255, 247, 237), (251, 146, 60))
    s.center("Customer AWS account", 2562, 538, F_HEAD, (154, 52, 18))

    # Billing icons. Captions end near y=352. Side arrows use y=268 and y=318.
    user, site, stripe = (130, 270), (430, 270), (760, 270)
    keys, tenants = (1180, 270), (1560, 270)
    for key, pos, name in (
        ("user", user, "User"),
        ("vercel", site, "Website"),
        ("stripe", stripe, "Stripe"),
        ("dynamodb", keys, "API keys"),
        ("dynamodb", tenants, "Tenants"),
    ):
        s.icon(key, *pos, name)

    s.poly([(user[0] + 38, 248), (site[0] - 38, 248)])
    s.tag(1, "sign up", 176, 214)
    s.poly([(site[0] - 38, 300), (user[0] + 38, 300)])
    s.tag(2, "show API key", 176, 312)

    s.poly([(site[0] + 38, 248), (stripe[0] - 38, 248)])
    s.tag(5, "start checkout", 500, 214)
    s.poly([(stripe[0] - 38, 300), (site[0] + 38, 300)])
    s.tag(6, "subscription webhook", 478, 312)

    # Above the icons, clear of the lane title (title ends ~104).
    s.poly([(site[0], 232), (site[0], 142), (keys[0], 142), (keys[0], 232)])
    s.tag(3, "store API key", 860, 108)
    s.poly([(site[0] + 22, 232), (site[0] + 22, 198), (tenants[0] - 22, 198), (tenants[0] - 22, 232)])
    s.tag(4, "write tenant record", 900, 166)

    # Below the captions. Enters Tenants from the right so it misses the caption.
    s.poly([(stripe[0], 360), (stripe[0], 450), (1660, 450), (1660, 270), (tenants[0] + 38, 270)])
    s.tag(7, "update plan tier", 780, 418)

    # Callers. Rows avoid the three gutter arrows at y=780, 920, 1060.
    rows = [
        ("agent", 680, "AI agent"),
        ("cli", 860, "CLI"),
        ("mcp", 1180, "MCP client"),
        ("github", 1380, "GitHub Actions"),
        ("k8s", 1560, "Kubernetes"),
        ("docker", 1740, "Sandbox"),
    ]
    bus = 340
    for key, cy, name in rows:
        s.icon(key, 160, cy, name)
        s.poly([(160 + 38, cy), (bus, cy)])
    s.poly([(bus, rows[0][1]), (bus, rows[-1][1])])

    api = (900, 920)
    slack = (900, 1280)
    s.icon("lambda", *api, "API")
    s.icon("slack", *slack, "Slack")

    s.poly([(bus, 780), (api[0] - 38, 780)])
    s.tag(8, "identity token and policy", 400, 746)
    s.poly([(bus, 1060), (api[0] - 38, 1060)])
    s.tag(14, "approve or deny", 460, 1026)
    s.poly([(api[0] - 38, 1180), (bus, 1180)])
    s.tag(22, "return session credentials", 390, 1190)

    s.poly([(api[0], api[1] + 62), (slack[0], slack[1] - 38)])
    s.tag(13, "request approval", 640, 1124)

    # API tables. Private spine at x=1120, branches only travel right.
    quotas, sessions, audit = (1960, 1100), (1960, 1340), (1960, 1580)
    s.icon("dynamodb", *quotas, "Quotas")
    s.icon("dynamodb", *sessions, "Sessions")
    s.icon("dynamodb", *audit, "Audit log")
    spine = 1120
    s.poly([(api[0] + 38, api[1] + 16), (spine, api[1] + 16), (spine, audit[1])])
    for number, label, target, tx in (
        (10, "check quota", quotas, 1400),
        (11, "store session", sessions, 1400),
        (12, "append audit event", audit, 1320),
    ):
        s.poly([(spine, target[1]), (target[0] - 38, target[1])])
        s.tag(number, label, tx, target[1] - 36)

    # 9 read tenant, up the left side of the API lane (x=700), under the
    # billing captions, then into the left edge of Tenants.
    s.poly([(api[0], api[1] - 38), (api[0], 700), (700, 700), (700, 450), (1480, 450), (1480, 270), (tenants[0] - 38, 270)])
    s.tag(9, "read tenant", 1180, 418)

    # Archive row, below the audit caption (~1640).
    checkpoint, kms, bucket = (1760, 1748), (2060, 1748), (1400, 1748)
    s.icon("lambda", *checkpoint, "Checkpoint")
    s.icon("kms", *kms, "KMS")
    s.icon("s3", *bucket, "S3")
    # Leave the audit icon on its right edge, drop below the caption,
    # then run left and down into the top of the checkpoint function.
    s.poly([
        (audit[0] + 38, audit[1] - 10),
        (2112, audit[1] - 10),
        (2112, 1664),
        (checkpoint[0], 1664),
        (checkpoint[0], checkpoint[1] - 38),
    ])
    s.tag(15, "audit log stream", 1488, 1600)
    s.poly([(checkpoint[0] + 40, checkpoint[1]), (kms[0] - 40, kms[1])])
    s.tag(16, "sign checkpoint", 1816, 1694)
    s.poly([(checkpoint[0] - 40, checkpoint[1]), (bucket[0] + 40, bucket[1])])
    s.tag(17, "store signed checkpoint", 1460, 1688)
    # 18 export, from the spine straight to S3 at the archive y.
    s.poly([(spine, bucket[1]), (bucket[0] - 38, bucket[1])])
    s.tag(18, "export audit log", 1204, 1648)

    sts, role, apis = (2380, 780), (2700, 780), (2700, 1480)
    s.icon("sts", *sts, "STS")
    s.icon("iam", *role, "IAM role")
    s.icon("apis", *apis, "Customer APIs")

    # 19 stays above the downward spine (spine begins at api y+16 = 936).
    s.poly([(api[0] + 38, 800), (sts[0] - 38, 800)])
    s.tag(19, "AssumeRole with External ID", 1460, 766)
    s.poly([(sts[0] + 38, sts[1]), (role[0] - 38, role[1])])
    s.tag(20, "scoped session policy", 2436, 746)
    # 21 runs under the STS caption and drops on the right of the IAM icon.
    s.poly([(api[0] + 38, 860), (2788, 860), (2788, apis[1]), (apis[0] + 38, apis[1])])
    s.tag(21, "brokered API call", 1600, 826)

    found = s.problems()
    if found:
        s.canvas.save("/tmp/arch-draft.png")
        print(f"{len(found)} collisions; draft /tmp/arch-draft.png")
        for item in found:
            print(" -", item)
        raise SystemExit(1)
    s.canvas.save(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
