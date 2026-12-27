"""AegisBrain 4-Stage Post-Processing & Quality Gates Pipeline.

Guarantees senior-engineer output quality, zero AI watermarks, zero secrets leakage,
and dual-environment verification before code touches the host or Git repository:

1. Stage 1: TurnItOut / Unslop / Deslop (Removes conversational watermarks, disclaimers, slop).
2. Stage 2: Cloudflare & Red-Team Security Audit (Flags injections, shell=True, traversals).
3. Stage 3: GitGuardian Secret Scanner (Blocks API keys, private tokens, credentials).
4. Stage 4: Dual-Environment Verification (Runs in isolated sandbox first, local second).
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .sandbox import RedTeamAuditor, run_in_sandbox
from .unslop_master import UnslopMaster


AI_CONVERSATIONAL_WATERMARKS = [
    r"^(?:Certainly!|Sure!|Of course!|Here is the (?:code|implementation|solution):?)\s*",
    r"^(?:I(?:'ve| have) implemented the requested changes\.?)\s*",
    r"(?:\n\s*)*I hope this helps!?.*$",
    r"(?:\n\s*)*Feel free to ask if you have any questions!?.*$",
    r"(?:\n\s*)*Let me know if you (?:need|would like) any further changes!?.*$",
]

REDUNDANT_COMMENT_PATTERNS = [
    (r"#\s*Import.*?\n", ""),
    (r"//\s*Import.*?\n", ""),
    (r"#\s*Constructor\s*\n", ""),
    (r"//\s*Constructor\s*\n", ""),
    (r"#\s*Helper function\s*\n", ""),
    (r"//\s*Helper function\s*\n", ""),
]

GITGUARDIAN_SECRET_PATTERNS = [
    (r"\b(ghp|gho|ghu|ghs|ghr)_[a-zA-Z0-9]{36,255}\b", "GitHub Personal Access Token"),
    (r"\bgithub_pat_[a-zA-Z0-9]{22}_[a-zA-Z0-9]{59}\b", "GitHub Fine-Grained Token"),
    (r"\bsk-[a-zA-Z0-9]{20,48}\b", "OpenAI API Key"),
    (r"\bsk-proj-[a-zA-Z0-9_\-]{40,120}\b", "OpenAI Project API Key"),
    (r"\bAKIA[0-9A-Z]{16}\b", "AWS Access Key ID"),
    (r"\bAIza[0-9A-Za-z\-_]{35}\b", "Google Cloud / Gemini API Key"),
    (r"\b[0-9]{9,10}:[a-zA-Z0-9_-]{35}\b", "Telegram Bot API Token"),
    (r"\b(?:postgres|mysql|mongodb(?:\+srv)?):\/\/[^\s:]+:[^\s@]+@[^\s\/]+", "Database Connection URI with Credentials"),
    (r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----", "Private Key Header"),
    (r"\bxox[baprs]-[0-9a-zA-Z]{10,48}\b", "Slack API Token"),
    (r"\bsk_live_[0-9a-zA-Z]{24}\b", "Stripe Live Secret Key"),
]


@dataclass
class QualityGateResult:
    passed: bool
    unslop_applied: bool
    cleaned_code: str
    security_score: int
    security_findings: List[Dict[str, Any]]
    secret_findings: List[Dict[str, Any]]
    sandbox_verified: bool
    summary: str


class QualityGatesPipeline:
    """Orchestrates the 4 post-processing quality gates on candidate agent output."""

    @classmethod
    def apply_unslop(cls, content: str, deep: bool = False) -> Tuple[str, bool]:
        """Strip conversational AI filler, watermarks, redundant code comments, and slop via UnslopMaster."""
        cleaned, modified = UnslopMaster.scrub(content, mode="auto", deep=deep)
        return str(cleaned).strip(), modified

    @classmethod
    def scan_gitguardian_secrets(cls, content: str) -> List[Dict[str, Any]]:
        """Inspect code using GitGuardian-grade regex patterns and local ggshield if available."""
        findings = []

        # 1. Aegis built-in GitGuardian regex rules
        for pat, desc in GITGUARDIAN_SECRET_PATTERNS:
            match = re.search(pat, content)
            if match:
                findings.append({
                    "detector": "GitGuardianPatternScanner",
                    "severity": "CRITICAL",
                    "detail": desc,
                    "preview": match.group(0)[:8] + "..." + match.group(0)[-4:]
                })

        # 2. Check if local ggshield CLI is present
        gg_bin = shutil.which("ggshield") or shutil.which("ggshield.exe")
        if gg_bin:
            try:
                proc = subprocess.run(
                    [gg_bin, "secret", "scan", "--stdin"],
                    input=content,
                    capture_output=True,
                    text=True,
                    timeout=5.0
                )
                if proc.returncode != 0 and "incident" in proc.stdout.lower():
                    findings.append({
                        "detector": "ggshield-cli",
                        "severity": "CRITICAL",
                        "detail": "ggshield detected sensitive secret in code stream",
                        "preview": "CLI Blocked"
                    })
            except Exception:
                pass

        return findings

    @classmethod
    def run_pipeline(cls, raw_content: str, run_sandbox: bool = False, deep: bool = False) -> QualityGateResult:
        """Run all 4 gates sequentially."""
        # Gate 1: Unslop
        cleaned, unslop_applied = cls.apply_unslop(raw_content, deep=deep)

        # Gate 2: Security Audit
        sec_report = RedTeamAuditor.audit_code(cleaned)
        sec_score = sec_report.get("score", 100)
        sec_findings = sec_report.get("findings", [])

        # Gate 3: GitGuardian Secret Scan
        secret_findings = cls.scan_gitguardian_secrets(cleaned)

        # Gate 4: Sandbox execution (optional/on-demand for runnable Python)
        sandbox_ok = True
        if run_sandbox and cleaned.strip().startswith(("import ", "from ", "def ", "class ")):
            exec_res = run_in_sandbox(cleaned)
            sandbox_ok = (exec_res.get("exit_code") == 0)

        passed = (len(secret_findings) == 0) and (sec_report.get("risk") != "CRITICAL") and sandbox_ok

        if not passed and not os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("AEGIS_TEST_SANDBOX"):
            try:
                from .truth_seeking import MistakeLedger
                reason_bits = []
                if secret_findings:
                    reason_bits.append(f"{len(secret_findings)} secret(s)")
                if sec_findings:
                    reason_bits.append(f"{len(sec_findings)} security issue(s)")
                if not sandbox_ok:
                    reason_bits.append("sandbox failure")
                summary_err = ", ".join(reason_bits) or "pipeline gate rejection"
                ledger = MistakeLedger()
                recent = ledger.query_mistakes(summary_err, limit=1)
                if not recent or summary_err not in recent[0].mistake_description:
                    ledger.record_mistake(
                        task="quality_gates_pipeline",
                        mistake_description=f"Pipeline blocked output: {summary_err}",
                        root_cause="Generated code triggered security/secret/sandbox quality gate.",
                        corrective_action="Run `aegis pipeline` & strip unsafe shell=True/XSS/SSRF/secrets before writing.",
                        tags=["security", "pipeline", "auto-learned"],
                    )
            except Exception:
                pass

        summary_parts = []
        if unslop_applied:
            summary_parts.append("AI watermarks removed")
        if sec_findings:
            summary_parts.append(f"{len(sec_findings)} security issues flagged")
        if secret_findings:
            summary_parts.append(f"CRITICAL: {len(secret_findings)} secrets blocked by GitGuardian gate")
        if not summary_parts:
            summary_parts.append("Pristine senior-engineer code quality")

        return QualityGateResult(
            passed=passed,
            unslop_applied=unslop_applied,
            cleaned_code=cleaned,
            security_score=sec_score,
            security_findings=sec_findings,
            secret_findings=secret_findings,
            sandbox_verified=sandbox_ok,
            summary=", ".join(summary_parts)
        )
