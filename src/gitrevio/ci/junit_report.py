"""Generate JUnit XML reports from Gitrevio analysis results.

Produces a standard JUnit XML file that all CI systems can display:
- GitHub Actions, GitLab CI, Jenkins, CircleCI, Azure Pipelines
"""

from typing import Any, Dict, List
from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom.minidom import parseString


def build_junit_xml(results: Dict[str, Any], threshold: int = 15) -> str:
    """Build a JUnit XML string from analysis results."""
    commit = results["commit"]
    git_stats = results.get("git_stats", {})
    git_ls = results.get("git_ls", [])
    analyzer_results = results.get("analyzers", {})

    testsuites = Element("testsuites")
    testsuites.set("name", f"gitrevio-{commit['hash'][:8]}")

    _add_stats_suite(testsuites, git_stats, commit)
    _add_files_suite(testsuites, git_ls, commit)

    # Add a suite per analyzer
    for name, data in analyzer_results.items():
        findings = data.get("findings", [])
        if name == "lizard":
            _add_lizard_suite(testsuites, findings, threshold)
        else:
            _add_generic_suite(testsuites, name, findings)

    raw = tostring(testsuites, encoding="unicode")
    return parseString(raw).toprettyxml(indent="  ", encoding=None)


def _add_stats_suite(parent: Element, git_stats: Dict[str, Any], commit: Dict[str, str]) -> None:
    overall = git_stats.get("overall", {})
    special = git_stats.get("special_changes", {})

    suite = SubElement(parent, "testsuite")
    suite.set("name", "git-stats")
    suite.set("tests", "1")
    suite.set("failures", "0")
    suite.set("errors", "0")

    tc = SubElement(suite, "testcase")
    tc.set("name", f"commit {commit['hash'][:8]}")
    tc.set("classname", "git-stats")

    props = SubElement(tc, "properties")
    for key, val in overall.items():
        p = SubElement(props, "property")
        p.set("name", key)
        p.set("value", str(val))
    for key, val in special.items():
        p = SubElement(props, "property")
        p.set("name", f"special.{key}")
        p.set("value", str(val))
    for ext, count in git_stats.get("file_types", {}).items():
        p = SubElement(props, "property")
        p.set("name", f"filetype.{ext}")
        p.set("value", str(count))

    parts = [
        f"+{overall.get('additions', 0)} -{overall.get('deletions', 0)}",
        f"{overall.get('files_changed', 0)} files changed",
    ]
    if overall.get("binary_files"):
        parts.append(f"{overall['binary_files']} binary")
    out = SubElement(tc, "system-out")
    out.text = " | ".join(parts)


def _add_files_suite(parent: Element, git_ls: List[str], commit: Dict[str, str]) -> None:
    suite = SubElement(parent, "testsuite")
    suite.set("name", "modified-files")
    suite.set("tests", str(max(1, len(git_ls))))
    suite.set("failures", "0")
    suite.set("errors", "0")

    if not git_ls:
        tc = SubElement(suite, "testcase")
        tc.set("name", "no-files-modified")
        tc.set("classname", "modified-files")
        return

    for filepath in git_ls:
        tc = SubElement(suite, "testcase")
        tc.set("name", filepath)
        tc.set("classname", "modified-files")


def _add_lizard_suite(parent: Element, findings: List[Dict[str, Any]], threshold: int) -> None:
    """Lizard gets special treatment — CCN threshold determines pass/fail."""
    failures = [f for f in findings if f.get("ccn", 0) > threshold]

    suite = SubElement(parent, "testsuite")
    suite.set("name", "complexity")
    suite.set("tests", str(max(1, len(findings))))
    suite.set("failures", str(len(failures)))
    suite.set("errors", "0")

    if not findings:
        tc = SubElement(suite, "testcase")
        tc.set("name", "no-functions-analyzed")
        tc.set("classname", "complexity")
        out = SubElement(tc, "system-out")
        out.text = "No analyzable functions found in this commit."
        return

    for func in findings:
        tc = SubElement(suite, "testcase")
        tc.set("name", func.get("name", "unknown"))
        tc.set("classname", func.get("file", "unknown"))
        tc.set("time", "0")

        props = SubElement(tc, "properties")
        for key in ("ccn", "nloc", "token", "parameter", "length", "line", "end_line"):
            if key in func:
                p = SubElement(props, "property")
                p.set("name", key)
                p.set("value", str(func[key]))

        ccn = func.get("ccn", 0)
        if ccn > threshold:
            fail = SubElement(tc, "failure")
            fail.set("message", f"CCN {ccn} exceeds threshold {threshold}")
            fail.set("type", "ComplexityViolation")
            fail.text = (
                f"Function: {func.get('long_name', func.get('name', ''))}\n"
                f"File: {func.get('file', '')}:{func.get('line', '')}-{func.get('end_line', '')}\n"
                f"Cyclomatic complexity: {ccn}\n"
                f"Threshold: {threshold}"
            )
        else:
            out = SubElement(tc, "system-out")
            out.text = f"CCN={ccn} nloc={func.get('nloc', '?')}"


def _add_generic_suite(parent: Element, name: str, findings: List[Dict[str, Any]]) -> None:
    """Generic suite for any analyzer — errors are failures, warnings pass."""
    errors = [f for f in findings if f.get("severity") == "error"]

    suite = SubElement(parent, "testsuite")
    suite.set("name", name)
    suite.set("tests", str(max(1, len(findings))))
    suite.set("failures", str(len(errors)))
    suite.set("errors", "0")

    if not findings:
        tc = SubElement(suite, "testcase")
        tc.set("name", "no-issues")
        tc.set("classname", name)
        out = SubElement(tc, "system-out")
        out.text = "No issues found."
        return

    for finding in findings:
        tc = SubElement(suite, "testcase")
        tc.set("name", f"{finding.get('name', 'unknown')} ({finding.get('file', '')}:{finding.get('line', '')})")
        tc.set("classname", finding.get("file", name))
        tc.set("time", "0")

        if finding.get("severity") == "error":
            fail = SubElement(tc, "failure")
            fail.set("message", finding.get("message", ""))
            fail.set("type", finding.get("name", "Error"))
            fail.text = f"File: {finding.get('file', '')}:{finding.get('line', '')}\n{finding.get('message', '')}"
        else:
            out = SubElement(tc, "system-out")
            out.text = finding.get("message", "")
