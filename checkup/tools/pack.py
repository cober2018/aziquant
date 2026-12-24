"""从仓库打出两个干净的交付包，附 sha256。用法：python3 tools/pack.py"""
import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "strategy_checkup"))
sys.dont_write_bytecode = True
sys.stdout.reconfigure(encoding="utf-8")  # 英文系统的 Windows 默认打不出中文
import check  # noqa: E402


def tracked(folder):
    """只收进了 git 的文件，缓存和体检报告自然不会混进去。"""
    out = subprocess.run(["git", "ls-files", "-z", folder], cwd=ROOT, capture_output=True, check=True).stdout.decode()
    return [Path(p) for p in out.split("\0") if p]


def pack(name, files):
    path = ROOT / "dist" / ("%s_v%s.zip" % (name, check.VERSION))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for inside, src in sorted(files.items()):
            info = zipfile.ZipInfo(inside, (2026, 1, 1, 0, 0, 0))  # 时间写死，内容不变 sha256 就不变
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(info, (ROOT / src).read_bytes())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_text("%s  %s\n" % (digest, path.name), encoding="utf-8")
    print(path, digest, sep="\n")


def main():
    if subprocess.run(["git", "status", "--porcelain", "strategy_checkup", "strategy_checkup_skill"], cwd=ROOT,
                      capture_output=True, check=True).stdout:
        sys.exit("有改动还没提交，先提交再打包。")
    for doc in ("strategy_checkup/使用说明.md", "strategy_checkup_skill/安装说明.md"):
        if not re.search(r"^版本 %s$" % re.escape(check.VERSION), (ROOT / doc).read_text(encoding="utf-8"), re.M):
            sys.exit("%s 里的版本号和 check.py 的 %s 不一样。" % (doc, check.VERSION))
    (ROOT / "dist").mkdir(exist_ok=True)
    pack("策略体检", {"策略体检/" + p.relative_to("strategy_checkup").as_posix(): p for p in tracked("strategy_checkup")})
    skill = {("" if p.name == "安装说明.md" else "strategy-checkup/") + p.relative_to("strategy_checkup_skill").as_posix(): p
             for p in tracked("strategy_checkup_skill")}
    skill["strategy-checkup/scripts/check.py"] = Path("strategy_checkup/check.py")
    pack("策略体检_AI技能", skill)


if __name__ == "__main__":
    main()
