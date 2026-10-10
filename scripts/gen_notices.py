"""앱에 넣는 오픈소스 고지(notices.json)를 만든다. 의존성을 바꾸면 다시 실행하고 결과를 커밋한다.

    python3 scripts/gen_notices.py

- Rust: `cargo tree`로 mobile_bridge가 기기 대상(Android arm64·iOS arm64)에 링크하는 크레이트(proc-macro·작업공간 제외).
  라이선스 전문은 크레이트 소스의 LICENSE* 파일이다(MIT를 고를 수 있으면 MIT 파일, 저작권 줄이 크레이트마다 다르다).
- Android: `:app:dependencies`의 releaseRuntimeClasspath 결정 버전과 Gradle 캐시의 POM 라이선스.
  Play 서비스 AAR 안의 third_party_licenses(구글이 고지하라고 넣어 둔 목록)도 펼친다.
- iOS 광고 SDK(Swift 패키지)와 앱이 직접 쓰는 것(DM-Font 가중치, 번들 글꼴)은 아래 MANUAL에 적는다.
- 같은 전문은 한 번만 넣는다. 형식: {"items": [{"name", "version", "license", "text"}], "texts": [전문]} (text는 texts 번호).
- 결과: apps/android/app/src/main/assets/notices.json, apps/ios/Songeulkkol/notices.json
"""
import glob
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "scripts/notices"
GUIDE = ROOT / "apps/android/app/src/main/assets/guide"
GRADLE_CACHE = Path.home() / ".gradle/caches/modules-2/files-2.1"
OUT = {"android": ROOT / "apps/android/app/src/main/assets/notices.json", "ios": ROOT / "apps/ios/Songeulkkol/notices.json"}
TARGETS = {"android": "aarch64-linux-android", "ios": "aarch64-apple-ios"}
STANDARD = {"Apache-2.0": TEXTS / "Apache-2.0.txt", "MPL-2.0": TEXTS / "MPL-2.0.txt"}
ADMOB_TERMS = "Google Mobile Ads SDK 이용약관: https://developers.google.com/admob/terms"

# (플랫폼, 이름, 버전, 라이선스, 전문 파일 또는 문자열)
MANUAL = [
    ("both", "DM-Font (clovaai/dmfont) 학습된 생성 모델", "v1.0.0", "MIT", ROOT / "ml/vendor/dmfont/LICENSE"),
    ("both", "Noto Sans KR (안내 글자)", "", "OFL-1.1", GUIDE / "OFL.txt"),
    ("both", "Gowun Batang", "", "OFL-1.1", GUIDE / "OFL-GowunBatang.txt"),
    ("both", "Gowun Dodum", "", "OFL-1.1", GUIDE / "OFL-GowunDodum.txt"),
    ("ios", "Google Mobile Ads SDK (Swift Package)", "13", "Apache-2.0", ADMOB_TERMS),
    ("ios", "Google User Messaging Platform (Swift Package)", "", "Apache-2.0", ADMOB_TERMS),
]


class Notices:
    def __init__(self):
        self.items, self.texts, self.index = [], [], {}

    def add(self, name: str, version: str, license: str, *texts: str):
        body = "\n\n".join(t.strip() for t in texts if t and t.strip())
        key = re.sub(r"\s+", " ", body)
        if key not in self.index:
            self.index[key] = len(self.texts)
            self.texts.append(body)
        self.items.append({"name": name, "version": version, "license": license, "text": self.index[key]})

    def dump(self, path: Path):
        seen, items = set(), []
        # 앱이 직접 쓰는 것(MANUAL: 생성 모델·글꼴)을 맨 위에, 나머지는 이름순
        manual = {name for _, name, *_ in MANUAL}
        for it in sorted(self.items, key=lambda i: (i["name"] not in manual, i["name"].lower())):
            k = (it["name"], it["version"])
            if k not in seen:
                seen.add(k)
                items.append(it)
        path.write_text(json.dumps({"items": items, "texts": self.texts}, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
        print(f"{path.relative_to(ROOT)}: 항목 {len(items)}개, 전문 {len(self.texts)}개, {path.stat().st_size // 1024}KB")


def standard(license: str) -> str:
    for spdx, path in STANDARD.items():
        if spdx in license:
            return path.read_text()
    sys.exit(f"표준 전문 없음: {license} (scripts/notices/에 넣는다)")


def rust_crates(target: str) -> list[tuple[str, str, str, Path]]:
    meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1"], cwd=ROOT, check=True,
                                     capture_output=True, text=True).stdout)
    dirs = {(p["name"], p["version"]): Path(p["manifest_path"]).parent for p in meta["packages"]}
    tree = subprocess.run(["cargo", "tree", "-p", "mobile_bridge", "-e", "normal", "--target", target, "--prefix", "none",
                           "-f", "{p}|{l}"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    out = set()
    for line in tree.splitlines():
        if "(proc-macro)" in line or "(/" in line:  # 컴파일 때만 쓰는 매크로, 작업공간 크레이트
            continue
        spec, _, license = line.replace(" (*)", "").partition("|")
        name, version = spec.split()[:2]
        out.add((name, version[1:], license, dirs[(name, version[1:])]))
    return sorted(out)


def crate_texts(license: str, src: Path) -> list[str]:
    files = sorted(p for p in src.iterdir() if re.match(r"(LICEN[CS]E|COPYING|NOTICE)", p.name, re.I) and p.is_file())
    mit = [p for p in files if "MIT" in p.name.upper()]
    if "MIT" in license and mit:
        files = mit + [p for p in files if "NOTICE" in p.name.upper() or "UNICODE" in p.name.upper()]
    texts = [p.read_text(errors="replace") for p in files]
    return texts or [standard(license)]


def gradle_deps() -> list[tuple[str, str, str]]:
    out = subprocess.run(["./gradlew", "-q", ":app:dependencies", "--configuration", "releaseRuntimeClasspath"],
                         cwd=ROOT / "apps/android", check=True, capture_output=True, text=True).stdout
    deps = set()
    for line in out.splitlines():
        m = re.search(r"--- ([\w.-]+):([\w.-]+):(\S+)(?: -> (\S+))?", line)
        if not m or line.rstrip().endswith("(c)"):
            continue
        version = m.group(4) or m.group(3)
        if "empty-to-avoid-conflict" not in version:
            deps.add((m.group(1), m.group(2), version))
    return sorted(deps)


def pom_licenses(group: str, artifact: str, version: str, depth: int = 0) -> list[tuple[str, str]]:
    poms = glob.glob(str(GRADLE_CACHE / group / artifact / version / "*" / f"{artifact}-{version}.pom"))
    if not poms or depth > 4:
        return []
    root = ET.parse(poms[0]).getroot()
    for e in root.iter():  # 이름공간을 떼어 낸다
        e.tag = e.tag.split("}")[-1]
    found = [(lic.findtext("name", "").strip(), lic.findtext("url", "").strip()) for lic in root.findall("licenses/license")]
    if found:
        return found
    parent = root.find("parent")
    if parent is None:
        return []
    return pom_licenses(parent.findtext("groupId", "").strip(), parent.findtext("artifactId", "").strip(),
                        parent.findtext("version", "").strip(), depth + 1)


def aar_third_party(group: str, artifact: str, version: str) -> list[tuple[str, str]]:
    out = []
    for aar in glob.glob(str(GRADLE_CACHE / group / artifact / version / "*" / f"{artifact}-{version}.aar")):
        z = zipfile.ZipFile(aar)
        if "third_party_licenses.json" not in z.namelist():
            continue
        index, body = json.loads(z.read("third_party_licenses.json")), z.read("third_party_licenses.txt")
        out += [(name, body[v["start"]:v["start"] + v["length"]].decode("utf-8", "replace")) for name, v in index.items()]
    return out


def spdx(name: str) -> str:
    n = name.lower()
    if "apache" in n:
        return "Apache-2.0"
    if "mit" in n:
        return "MIT"
    if "bsd" in n:
        return "BSD"
    return name


def main() -> None:
    notices = {p: Notices() for p in OUT}
    for plat, n in notices.items():
        for where, name, version, license, text in MANUAL:
            if where in ("both", plat):
                body = text.read_text() if isinstance(text, Path) else f"{text}\n\n{standard(license)}"
                n.add(name, version, license, body)
        for name, version, license, src in rust_crates(TARGETS[plat]):
            n.add(name, version, license, *crate_texts(license, src))

    android = notices["android"]
    for group, artifact, version in gradle_deps():
        lics = pom_licenses(group, artifact, version)
        names = [spdx(name) for name, _ in lics] or ["(POM에 라이선스 없음)"]
        license = " / ".join(dict.fromkeys(names))
        if "Apache-2.0" in names:
            body = standard("Apache-2.0")
        else:
            body = "\n".join(f"{name}: {url}" for name, url in lics) or f"{group}:{artifact}"
        android.add(f"{group}:{artifact}", version, license, body)
        for name, text in aar_third_party(group, artifact, version):
            android.add(name, "", "(Google Play 서비스 고지)", text)
    missing = [i["name"] for i in android.items if i["license"].startswith("(POM")]
    if missing:
        print("POM에 라이선스가 없는 항목(직접 확인):", ", ".join(missing))
    for plat, n in notices.items():
        n.dump(OUT[plat])


if __name__ == "__main__":
    main()
