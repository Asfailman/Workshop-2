"""
Verification tests for SV/Dr handoff documentation, requirements.txt,
.gitignore hygiene, and humanoid robot integration references.
"""

import os
import re
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel_path: str) -> str:
    full_path = os.path.join(ROOT_DIR, rel_path)
    with open(full_path, "r", encoding="utf-8") as f:
        return f.read()


class TestHandoffDocsAndDeps(unittest.TestCase):
    def test_requirements_txt_active_and_optional_packages(self):
        req = _read("requirements.txt")
        lines = [line.strip() for line in req.splitlines()]
        active_lines = [line for line in lines if line and not line.startswith("#")]
        active_text = "\n".join(active_lines)

        for pkg in [
            "fastapi",
            "uvicorn[standard]",
            "pydantic",
            "python-multipart",
            "requests",
            "httpx",
            "python-dotenv",
            "ollama",
            "SpeechRecognition",
            "cffi",
            "soundfile",
            "numpy",
            "pywhispercpp",
            "faster-whisper",
            "pytest",
            "pytest-asyncio",
        ]:
            self.assertIn(pkg, active_text, f"Missing active package: {pkg}")

        # Optional heavy/fallback STT packages must be commented out
        for opt_pkg in ["openai-whisper", "vosk"]:
            self.assertNotIn(opt_pkg, active_text, f"{opt_pkg} should be commented out as optional")
            self.assertTrue(
                any(line.startswith("#") and opt_pkg in line for line in lines),
                f"{opt_pkg} should be listed in a comment as optional",
            )

    def test_gitignore_covers_agent_and_runtime_artifacts(self):
        gi = _read(".gitignore")
        for pattern in [
            ".agents/agents/",
            ".agents/rules/",
            ".agents/workflows/",
            ".agents/ecc-install-state.json",
            ".claude/",
            ".codex/",
            "node_modules/",
            "ngrok.exe",
            "*.ggml",
            "*debug_audio*.wav",
        ]:
            self.assertIn(pattern, gi, f"Missing .gitignore rule: {pattern}")

    def test_robot_integration_guide_exists_and_documents_real_seams(self):
        guide_path = os.path.join(ROOT_DIR, "docs", "ROBOT_INTEGRATION_GUIDE.md")
        self.assertTrue(os.path.isfile(guide_path), "docs/ROBOT_INTEGRATION_GUIDE.md must exist")
        guide = _read("docs/ROBOT_INTEGRATION_GUIDE.md")

        for token in [
            "RobotNavigationBridge.kt",
            "onRouteCalculated",
            "robot_waypoints",
            "module_1_back_end/backend/core/config.py",
            "ROBOT_IP",
            "ROBOT_PORT",
            "handoff",
            "route_info",
            "docs/legacy_daman_starter",
            "/api/v1/assistant/query",
            "/api/v1/route/",
        ]:
            self.assertIn(token, guide, f"Robot guide missing expected reference: {token}")

    def test_readme_and_module_docs_are_up_to_date(self):
        readme = _read("README.md")
        for token in [
            "download_models.py",
            "llama3.2:3b",
            "ApiService.kt",
            "/api/v1/assistant/chat/voice",
            "/api/v1/assistant/stt",
            "/api/v1/route/",
            "/api/v1/recommend/",
            "docs/ROBOT_INTEGRATION_GUIDE.md",
            "Node.js",
        ]:
            self.assertIn(token, readme, f"README.md missing: {token}")

        models_readme = _read("models/README.md")
        self.assertIn("llama3.2:3b", models_readme)
        self.assertIn("faster-whisper", models_readme)

        backend_readme = _read("module_1_back_end/readme.md")
        self.assertNotIn("NOT IMPLEMENTED", backend_readme)
        self.assertNotIn("locations.json is `[]`", backend_readme)

        contract = _read("module_1_back_end/docs/api_contract.md")
        self.assertNotIn("DRAFT (not final)", contract)
        self.assertIn("/api/v1/assistant/chat/voice", contract)
        self.assertIn("handoff", contract)

        ai_readme = _read("AI/README.md")
        self.assertNotIn("/api/v1/assistant/chat`", ai_readme)
        self.assertIn("/api/v1/assistant/query", ai_readme)

    def test_all_local_markdown_links_resolve(self):
        md_files = [
            "README.md",
            "docs/ROBOT_INTEGRATION_GUIDE.md",
            "models/README.md",
            "module_1_back_end/readme.md",
            "module_1_back_end/docs/api_contract.md",
            "AI/README.md",
            "AI/NLP_Desc.md",
            "AI/recommendation/README.md",
        ]
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for rel_md in md_files:
            content = _read(rel_md)
            base_dir = os.path.dirname(os.path.join(ROOT_DIR, rel_md))
            for raw_target in link_re.findall(content):
                if raw_target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_path = raw_target.split("#", 1)[0]
                if not target_path:
                    continue
                resolved = os.path.normpath(os.path.join(base_dir, target_path))
                self.assertTrue(
                    os.path.exists(resolved),
                    f"Broken link in {rel_md}: {raw_target} -> {resolved}",
                )


if __name__ == "__main__":
    unittest.main()
