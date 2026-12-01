"""Read-only static analysis of a folder/file the USER explicitly selects (V1.6).

Safety: only the given path (must be inside the user's home, symlinks that leave
it are skipped), files are opened read-only, secret-looking files are never
opened, hidden/build/vendor directories are skipped, size/count limits apply.
Findings never include secret values (only file:line and the pattern name).
Nothing is executed and nothing is written."""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

MAX_FILES = 400
MAX_FILE_BYTES = 300_000
MAX_TOTAL_BYTES = 5_000_000
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__", "build", "install", "log", "dist", ".tox",
             ".mypy_cache", ".pytest_cache", ".idea", ".vscode", "site-packages", "third_party", "external"}
SECRET_FILE_RE = re.compile(r"(^\.env|\.pem$|\.key$|\.p12$|\.pfx$|id_rsa|id_ed25519|credentials|secret|token|\.kdbx$|\.keystore$)", re.I)
CODE_EXT = {".py": "python", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".h": "cpp", ".c": "c", ".js": "js", ".ts": "ts"}
SECRET_PATTERNS = [("AWS erişim anahtarı", re.compile(r"AKIA[0-9A-Z]{16}")),
                   ("özel anahtar bloğu", re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----")),
                   ("koda gömülü parola/token", re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*['\"][^'\"\s]{6,}['\"]"))]
PY_RISK = [("eval/exec", re.compile(r"\b(eval|exec)\s*\(")), ("shell=True", re.compile(r"shell\s*=\s*True")),
           ("pickle.load(s)", re.compile(r"pickle\.loads?\(")), ("yaml.load (SafeLoader yok)", re.compile(r"yaml\.load\((?![^)]*SafeLoader)")),
           ("os.system", re.compile(r"os\.system\(")), ("verify=False (TLS)", re.compile(r"verify\s*=\s*False"))]
CPP_RISK = [("strcpy/sprintf/gets", re.compile(r"\b(strcpy|sprintf|gets)\s*\(")), ("system()", re.compile(r"\bsystem\s*\(")),
            ("ham new (sahiplik?)", re.compile(r"=\s*new\s+\w"))]
ROS_PATTERNS = {"nodes": re.compile(r"(rclpy\.create_node|class\s+\w+\(\s*Node\s*\)|rclcpp::Node|std::make_shared<\w*Node>)"),
                "publishers": re.compile(r"create_publisher"), "subscriptions": re.compile(r"create_subscription"),
                "timers": re.compile(r"create_timer|create_wall_timer"), "services": re.compile(r"create_service|create_client"),
                "parameters": re.compile(r"declare_parameter"), "qos": re.compile(r"QoSProfile|rclpy\.qos|rclcpp::QoS"),
                "actions": re.compile(r"ActionServer|ActionClient|rclcpp_action")}


class AnalysisError(ValueError):
    code = "invalid_path"


def _cc(node) -> int:
    """McCabe-style complexity: 1 + decision points."""
    n = 1
    for sub in ast.walk(node):
        if isinstance(sub, (ast.If, ast.For, ast.While, ast.IfExp, ast.ExceptHandler, ast.With, ast.Assert, ast.comprehension,
                            ast.AsyncFor, ast.AsyncWith, ast.Match)):
            n += 1
        elif isinstance(sub, ast.BoolOp):
            n += len(sub.values) - 1
    return n


def analyze_python(text: str, rel: str, findings: list, metrics: dict) -> None:
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        findings.append({"file": rel, "line": e.lineno or 0, "kind": "syntax", "severity": "high", "message": f"sözdizimi hatası: {e.msg}"})
        return
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    metrics["functions"] += len(funcs)
    metrics["classes"] += len(classes)
    metrics["documented_functions"] += sum(1 for f in funcs if ast.get_docstring(f))
    for f in funcs:
        cc = _cc(f)
        length = (getattr(f, "end_lineno", f.lineno) or f.lineno) - f.lineno + 1
        metrics["complexity"].append(cc)
        if cc > 10:
            findings.append({"file": rel, "line": f.lineno, "kind": "complexity", "severity": "medium",
                             "message": f"{f.name}: döngüsel karmaşıklık {cc} (> 10)"})
        if length > 60:
            findings.append({"file": rel, "line": f.lineno, "kind": "long_function", "severity": "low", "message": f"{f.name}: {length} satır (> 60)"})
    for c in classes:
        methods = [n for n in c.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        if len(methods) > 20:
            findings.append({"file": rel, "line": c.lineno, "kind": "large_class", "severity": "low",
                             "message": f"{c.name}: {len(methods)} metot (tek sorumluluk ilkesi?)"})
    for h in ast.walk(tree):
        if isinstance(h, ast.ExceptHandler):
            if h.type is None:
                findings.append({"file": rel, "line": h.lineno, "kind": "error_handling", "severity": "medium", "message": "çıplak except:"})
            elif len(h.body) == 1 and isinstance(h.body[0], ast.Pass):
                findings.append({"file": rel, "line": h.lineno, "kind": "error_handling", "severity": "medium", "message": "hata sessizce yutuluyor (except …: pass)"})
        if isinstance(h, ast.Call) and getattr(h.func, "id", None) == "open":
            parent_with = False  # approximate: flag opens not used as a context manager
            for w in ast.walk(tree):
                if isinstance(w, (ast.With, ast.AsyncWith)) and any(it.context_expr is h for it in w.items):
                    parent_with = True
                    break
            if not parent_with:
                findings.append({"file": rel, "line": h.lineno, "kind": "resource", "severity": "low", "message": "open() with bloğu dışında (kapatılmayabilir)"})


def analyze(path_str: str, home: Path | None = None) -> dict:
    home = (home or Path.home()).resolve()
    p = Path(os.path.expanduser(path_str)).resolve()
    if not str(p).startswith(str(home) + os.sep) and p != home:
        raise AnalysisError("yalnızca ev dizininizin altındaki, açıkça seçtiğiniz bir yol analiz edilir")
    if p == home:
        raise AnalysisError("ev dizininin tamamı analiz edilmez; bir proje klasörü seçin")
    if not p.exists():
        raise AnalysisError("yol bulunamadı")
    files: list[Path] = []
    skipped = {"secret_files": 0, "too_large": 0, "outside_or_link": 0, "limit": 0}
    if p.is_file():
        files = [p]
    else:
        for root, dirs, names in os.walk(p, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
            for n in sorted(names):
                fp = Path(root) / n
                if fp.is_symlink():
                    real = fp.resolve()
                    if not str(real).startswith(str(p)):
                        skipped["outside_or_link"] += 1
                        continue
                if SECRET_FILE_RE.search(n):
                    skipped["secret_files"] += 1
                    continue
                if fp.suffix.lower() in CODE_EXT or n in ("package.xml", "CMakeLists.txt", "setup.py") or n.endswith(".launch.py"):
                    files.append(fp)
                if len(files) >= MAX_FILES:
                    skipped["limit"] += 1
                    break
            if len(files) >= MAX_FILES:
                break
    metrics = {"files": 0, "loc": 0, "functions": 0, "classes": 0, "documented_functions": 0, "complexity": [], "by_language": {},
               "test_files": 0, "ros": {k: 0 for k in ROS_PATTERNS}, "ros_packages": 0}
    findings: list[dict] = []
    total = 0
    for fp in files:
        try:
            size = fp.stat().st_size
        except OSError:
            continue
        if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES:
            skipped["too_large"] += 1
            continue
        total += size
        try:
            with open(fp, encoding="utf-8", errors="replace") as fh:  # read-only
                text = fh.read()
        except OSError:
            continue
        rel = str(fp.relative_to(p)) if fp != p else fp.name
        lang = CODE_EXT.get(fp.suffix.lower(), "build")
        metrics["files"] += 1
        lines = text.splitlines()
        loc = sum(1 for ln in lines if ln.strip() and not ln.strip().startswith(("#", "//")))
        metrics["loc"] += loc
        metrics["by_language"][lang] = metrics["by_language"].get(lang, 0) + loc
        name = fp.name.lower()
        if name.startswith("test_") or name.endswith("_test.py") or "/test" in rel.lower() or "gtest" in text[:4000]:
            metrics["test_files"] += 1
        if fp.name == "package.xml":
            metrics["ros_packages"] += 1
        for k, rx in ROS_PATTERNS.items():
            metrics["ros"][k] += len(rx.findall(text))
        for label, rx in SECRET_PATTERNS:
            for m in rx.finditer(text):
                findings.append({"file": rel, "line": text.count("\n", 0, m.start()) + 1, "kind": "secret", "severity": "high",
                                 "message": f"{label} olabilir (değer gösterilmez)"})
        risks = PY_RISK if lang == "python" else CPP_RISK if lang in ("cpp", "c") else []
        for label, rx in risks:
            for m in rx.finditer(text):
                findings.append({"file": rel, "line": text.count("\n", 0, m.start()) + 1, "kind": "security", "severity": "medium",
                                 "message": label})
        if lang == "python":
            analyze_python(text, rel, findings, metrics)
    cc = metrics.pop("complexity")
    metrics["complexity_avg"] = round(sum(cc) / len(cc), 2) if cc else None
    metrics["complexity_max"] = max(cc) if cc else None
    metrics["doc_ratio"] = round(metrics["documented_functions"] / metrics["functions"], 3) if metrics["functions"] else None
    metrics["test_ratio"] = round(metrics["test_files"] / metrics["files"], 3) if metrics["files"] else 0
    ros = metrics["ros"]
    notes = []
    if metrics["ros_packages"] or ros["nodes"]:
        if ros["publishers"] + ros["subscriptions"] and not ros["qos"]:
            notes.append("Yayıncı/abone var ama açık QoS profili yok (sensör verisi için best_effort/keep_last değerlendirin).")
        if ros["nodes"] and not ros["parameters"]:
            notes.append("Düğümlerde declare_parameter yok: ayarlar koda gömülü olabilir.")
        if not metrics["test_files"]:
            notes.append("ROS paketlerinde test dosyası bulunamadı (launch_testing / pytest / gtest).")
    if metrics["files"] and metrics["test_ratio"] < 0.1:
        notes.append("Test dosyası oranı %10'un altında.")
    sev = {"high": 0, "medium": 0, "low": 0}
    for f in findings:
        sev[f["severity"]] = sev.get(f["severity"], 0) + 1
    return {"path": str(p), "metrics": metrics, "findings": findings[:500], "findings_by_severity": sev, "architecture_notes": notes,
            "skipped": skipped, "read_only": True,
            "method": "Statik analiz: Python için AST (karmaşıklık, uzunluk, hata yönetimi, kaynak), C/C++ için desen arama; "
                      "ROS 2 desenleri; gizli anahtar desenleri (değerler gösterilmez). Kod çalıştırılmadı."}
