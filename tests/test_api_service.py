from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api_service.main import app
from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.exception_handler import ExceptionRow, PipelineError
from run_pipeline import PipelineRunResult, PipelineSummary

_REQUIRED_RESPONSE_KEYS = {
    "status",
    "file_path",
    "mode",
    "summary",
    "approved_rows",
    "needs_approval_rows",
    "errors",
}

_REQUIRED_FOLDER_RESPONSE_KEYS = {
    "status",
    "input_folder",
    "mode",
    "total_files_found",
    "total_files_processed",
    "total_files_failed",
    "summary",
    "files",
}

_REQUIRED_FOLDER_FILE_KEYS = {
    "file_path",
    "status",
    "summary",
    "approved_rows",
    "needs_approval_rows",
    "errors",
}


def _build_parse_only_result() -> PipelineRunResult:
    source_row = ParsedSourceRow(
        row_id="row-0001",
        dept_id="D15",
        raw_description="BS 5PK WHITE SPORT TERRY TL",
        canonical_description="BS 5PK WHITE SPORT TERRY TL",
    )
    return PipelineRunResult(
        input_file=None,
        run_mode="parse_only",
        source_rows=[source_row],
        proxy_items=[],
        match_results=[],
        exception_rows=[],
        ro_payloads=[],
        errors=[],
        summary=PipelineSummary(
            source_rows=1,
            proxy_items=0,
            matched_rows=0,
            review_rows=0,
            no_match_rows=0,
            exception_rows=0,
            ro_payloads=0,
        ),
    )


def _build_full_result(
    *,
    include_pipeline_error: bool = False,
    review_only: bool = False,
) -> PipelineRunResult:
    source_rows = [
        ParsedSourceRow(
            row_id="row-0001",
            dept_id="D15",
            raw_description="5PK BLACK CREW SOCKS",
            canonical_description="5PK BLACK CREW SOCKS",
        ),
        ParsedSourceRow(
            row_id="row-0002",
            dept_id="D15",
            raw_description="5PK BLACK ANKLE SOCKS",
            canonical_description="5PK BLACK ANKLE SOCKS",
        ),
    ]
    proxy_items = [
        ProxyItem(
            proxy_id=101,
            proxy_code="PX101",
            description="5PK BLACK CREW SOCKS",
            canonical_description="5PK BLACK CREW SOCKS",
        ),
        ProxyItem(
            proxy_id=202,
            proxy_code="PX202",
            description="5PK BLACK ANKLE SOCKS",
            canonical_description="5PK BLACK ANKLE SOCKS",
        ),
    ]

    review_candidate = MatchCandidate(
        row_id="row-0002",
        proxy_id=202,
        score=0.72,
        rank=1,
        matched_attributes=["pack_size", "color"],
        missing_attributes=["length_category"],
        conflicting_attributes=[],
    )

    match_results: list[MatchResult] = [
        MatchResult(
            row_id="row-0002",
            status="review",
            decision_stage="review_after_family",
            match_type="review_after_family",
            selected_proxy=202,
            confidence=0.72,
            reason="review_after_family",
            top_candidates=[review_candidate],
        )
    ]
    if not review_only:
        match_results.insert(
            0,
            MatchResult(
                row_id="row-0001",
                status="matched",
                decision_stage="direct_match",
                match_type="direct_match",
                selected_proxy=101,
                confidence=0.94,
                reason="direct_match",
                top_candidates=[
                    MatchCandidate(
                        row_id="row-0001",
                        proxy_id=101,
                        score=0.94,
                        rank=1,
                        matched_attributes=["canonical_description", "pack_size", "color"],
                        missing_attributes=[],
                        conflicting_attributes=[],
                    )
                ],
            ),
        )

    exception_rows = [
        ExceptionRow(
            row_id="row-0002",
            description="5PK BLACK ANKLE SOCKS",
            top_candidates=[review_candidate],
            reason="Candidate ranking is not decisive and requires review.",
            match_status="review",
            failure_stage="ambiguous_ranking",
            diagnostic_summary="Candidate ranking is not decisive and requires review.",
            retrieval_level=3,
            retrieval_path="level3:retrieval_keys_or_identity_tokens",
            retrieval_candidate_count=1,
            retrieval_diagnostics={"selected_candidate_count": 1},
        )
    ]

    errors: list[PipelineError] = []
    status_rows = {
        "matched_rows": 0 if review_only else 1,
        "review_rows": 1,
    }
    if include_pipeline_error:
        errors.append(
            PipelineError(
                error_type="RuntimeError",
                message="Oracle enrichment timeout.",
                context={"stage": "match_rows"},
            )
        )

    return PipelineRunResult(
        input_file=None,
        run_mode="full",
        source_rows=source_rows,
        proxy_items=proxy_items,
        match_results=match_results,
        exception_rows=exception_rows,
        ro_payloads=[],
        errors=errors,
        summary=PipelineSummary(
            source_rows=len(source_rows),
            proxy_items=len(proxy_items),
            matched_rows=status_rows["matched_rows"],
            review_rows=status_rows["review_rows"],
            no_match_rows=0,
            exception_rows=len(exception_rows),
            ro_payloads=0,
        ),
    )


class ApiServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def _write_temp_file(self, filename: str, content: bytes) -> Path:
        target = Path(self.temp_dir.name) / filename
        target.write_bytes(content)
        return target

    def _write_pdf(self, filename: str = "sample.pdf") -> Path:
        return self._write_temp_file(filename, b"%PDF-1.4\n%mock\n")

    def _write_pdfs(self, *filenames: str) -> list[Path]:
        return [self._write_pdf(filename) for filename in filenames]

    def test_health_endpoint(self) -> None:
        response = self.client.get("/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_process_parse_only_valid_request(self) -> None:
        file_path = self._write_pdf()
        with patch("api_service.service.run_parse_only", return_value=_build_parse_only_result()):
            response = self.client.post(
                "/v1/process",
                json={"file_path": str(file_path), "mode": "parse_only"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload.keys()), _REQUIRED_RESPONSE_KEYS)
        self.assertEqual(payload["mode"], "parse_only")
        self.assertEqual(payload["approved_rows"], [])
        self.assertEqual(payload["needs_approval_rows"], [])
        self.assertIsInstance(payload["summary"], dict)
        self.assertIn("approved_rows", payload["summary"])
        self.assertIn("needs_approval_rows", payload["summary"])
        self.assertIsInstance(payload["errors"], list)

    def test_process_full_valid_request(self) -> None:
        file_path = self._write_pdf()
        with patch("api_service.service.run", return_value=_build_full_result()):
            response = self.client.post(
                "/v1/process",
                json={"file_path": str(file_path), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload.keys()), _REQUIRED_RESPONSE_KEYS)
        self.assertEqual(payload["mode"], "full")
        self.assertEqual(len(payload["approved_rows"]), 1)
        self.assertEqual(len(payload["needs_approval_rows"]), 1)
        self.assertEqual(payload["approved_rows"][0]["decision_stage"], "direct_match")
        self.assertEqual(payload["needs_approval_rows"][0]["status"], "review")
        self.assertEqual(payload["summary"]["approved_rows"], 1)
        self.assertEqual(payload["summary"]["needs_approval_rows"], 1)

    def test_invalid_mode_returns_422(self) -> None:
        file_path = self._write_pdf()
        response = self.client.post(
            "/v1/process",
            json={"file_path": str(file_path), "mode": "invalid_mode"},
        )

        self.assertEqual(response.status_code, 422)
        payload = response.json()
        self.assertIn("detail", payload)

    def test_missing_file_returns_404(self) -> None:
        missing_path = Path(self.temp_dir.name) / "missing.pdf"
        response = self.client.post(
            "/v1/process",
            json={"file_path": str(missing_path), "mode": "parse_only"},
        )

        self.assertEqual(response.status_code, 404)
        payload = response.json()
        self.assertEqual(payload["detail"]["error_code"], "file_not_found")

    def test_non_pdf_input_returns_400(self) -> None:
        text_path = self._write_temp_file("sample.txt", b"plain text")
        response = self.client.post(
            "/v1/process",
            json={"file_path": str(text_path), "mode": "parse_only"},
        )

        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertEqual(payload["detail"]["error_code"], "unsupported_file_type")

    def test_response_shape_consistency_with_partial_pipeline_errors(self) -> None:
        file_path = self._write_pdf()
        with patch("api_service.service.run", return_value=_build_full_result(include_pipeline_error=True)):
            response = self.client.post(
                "/v1/process",
                json={"file_path": str(file_path), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload.keys()), _REQUIRED_RESPONSE_KEYS)
        self.assertEqual(payload["status"], "partial_success")
        self.assertIsInstance(payload["approved_rows"], list)
        self.assertIsInstance(payload["needs_approval_rows"], list)
        self.assertIsInstance(payload["errors"], list)
        self.assertGreaterEqual(len(payload["errors"]), 1)
        first_error = payload["errors"][0]
        self.assertIn("error_type", first_error)
        self.assertIn("message", first_error)
        self.assertIn("context", first_error)

    def test_business_review_rows_are_http_200(self) -> None:
        file_path = self._write_pdf()
        with patch("api_service.service.run", return_value=_build_full_result(review_only=True)):
            response = self.client.post(
                "/v1/process",
                json={"file_path": str(file_path), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["approved_rows"], [])
        self.assertGreater(len(payload["needs_approval_rows"]), 0)
        self.assertEqual(payload["errors"], [])

    def test_technical_runtime_failure_returns_500(self) -> None:
        file_path = self._write_pdf()
        with patch("api_service.service.run", side_effect=RuntimeError("boom")):
            response = self.client.post(
                "/v1/process",
                json={"file_path": str(file_path), "mode": "full"},
            )

        self.assertEqual(response.status_code, 500)
        payload = response.json()
        self.assertEqual(payload["detail"]["error_code"], "pipeline_runtime_failure")

    def test_process_folder_full_valid_multiple_pdfs(self) -> None:
        self._write_pdfs("a.pdf", "b.pdf")
        self._write_temp_file("ignore.txt", b"plain text")

        with patch("api_service.service.run", return_value=_build_full_result()) as mock_run:
            response = self.client.post(
                "/v1/process-folder",
                json={"input_folder": str(self.temp_dir.name), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload.keys()), _REQUIRED_FOLDER_RESPONSE_KEYS)
        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["mode"], "full")
        self.assertEqual(payload["total_files_found"], 2)
        self.assertEqual(payload["total_files_processed"], 2)
        self.assertEqual(payload["total_files_failed"], 0)
        self.assertEqual(len(payload["files"]), 2)
        self.assertTrue(
            all(set(file_payload.keys()) == _REQUIRED_FOLDER_FILE_KEYS for file_payload in payload["files"])
        )
        self.assertEqual(mock_run.call_count, 2)

    def test_process_folder_parse_only_valid_request(self) -> None:
        self._write_pdfs("a.pdf", "b.pdf")

        with patch("api_service.service.run_parse_only", return_value=_build_parse_only_result()) as mock_run:
            response = self.client.post(
                "/v1/process-folder",
                json={"input_folder": str(self.temp_dir.name), "mode": "parse_only"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["mode"], "parse_only")
        self.assertEqual(payload["total_files_found"], 2)
        self.assertEqual(payload["total_files_processed"], 2)
        self.assertEqual(payload["total_files_failed"], 0)
        self.assertEqual(payload["summary"]["approved_rows"], 0)
        self.assertEqual(payload["summary"]["needs_approval_rows"], 0)
        for file_payload in payload["files"]:
            self.assertEqual(file_payload["approved_rows"], [])
            self.assertEqual(file_payload["needs_approval_rows"], [])
            self.assertEqual(file_payload["summary"]["approved_rows"], 0)
            self.assertEqual(file_payload["summary"]["needs_approval_rows"], 0)
        self.assertEqual(mock_run.call_count, 2)

    def test_process_folder_invalid_path_returns_404(self) -> None:
        missing_folder = Path(self.temp_dir.name) / "missing-folder"
        response = self.client.post(
            "/v1/process-folder",
            json={"input_folder": str(missing_folder), "mode": "full"},
        )

        self.assertEqual(response.status_code, 404)
        payload = response.json()
        self.assertEqual(payload["detail"]["error_code"], "folder_not_found")

    def test_process_folder_empty_folder_returns_400(self) -> None:
        response = self.client.post(
            "/v1/process-folder",
            json={"input_folder": str(self.temp_dir.name), "mode": "full"},
        )

        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertEqual(payload["detail"]["error_code"], "no_pdf_files_found")

    def test_process_folder_mixed_per_file_outcomes(self) -> None:
        self._write_pdfs("a.pdf", "b.pdf", "c.pdf")

        with patch(
            "api_service.service.run",
            side_effect=[_build_full_result(), RuntimeError("boom"), _build_full_result()],
        ) as mock_run:
            response = self.client.post(
                "/v1/process-folder",
                json={"input_folder": str(self.temp_dir.name), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total_files_found"], 3)
        self.assertEqual(payload["total_files_processed"], 2)
        self.assertEqual(payload["total_files_failed"], 1)
        statuses = [file_payload["status"] for file_payload in payload["files"]]
        self.assertEqual(statuses.count("failed"), 1)
        failed_payload = next(
            file_payload for file_payload in payload["files"] if file_payload["status"] == "failed"
        )
        self.assertEqual(failed_payload["errors"][0]["error_type"], "pipeline_runtime_failure")
        self.assertEqual(mock_run.call_count, 3)

    def test_process_folder_response_shape_consistency(self) -> None:
        self._write_pdf("shape.pdf")

        with patch("api_service.service.run", return_value=_build_full_result(include_pipeline_error=True)):
            response = self.client.post(
                "/v1/process-folder",
                json={"input_folder": str(self.temp_dir.name), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload.keys()), _REQUIRED_FOLDER_RESPONSE_KEYS)
        self.assertEqual(len(payload["files"]), 1)
        file_payload = payload["files"][0]
        self.assertEqual(set(file_payload.keys()), _REQUIRED_FOLDER_FILE_KEYS)
        summary_keys = {
            "source_rows",
            "proxy_items",
            "matched_rows",
            "review_rows",
            "no_match_rows",
            "exception_rows",
            "ro_payloads",
            "approved_rows",
            "needs_approval_rows",
        }
        self.assertEqual(set(payload["summary"].keys()), summary_keys)
        self.assertEqual(set(file_payload["summary"].keys()), summary_keys)

    def test_process_folder_aggregate_summary_correctness(self) -> None:
        self._write_pdfs("one.pdf", "two.pdf")

        with patch("api_service.service.run", return_value=_build_full_result()):
            response = self.client.post(
                "/v1/process-folder",
                json={"input_folder": str(self.temp_dir.name), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        summary = payload["summary"]
        self.assertEqual(summary["source_rows"], 4)
        self.assertEqual(summary["proxy_items"], 4)
        self.assertEqual(summary["matched_rows"], 2)
        self.assertEqual(summary["review_rows"], 2)
        self.assertEqual(summary["no_match_rows"], 0)
        self.assertEqual(summary["exception_rows"], 2)
        self.assertEqual(summary["ro_payloads"], 0)
        self.assertEqual(summary["approved_rows"], 2)
        self.assertEqual(summary["needs_approval_rows"], 2)

    def test_process_folder_one_file_failure_does_not_stop_batch(self) -> None:
        self._write_pdfs("a.pdf", "b.pdf")

        with patch("api_service.service.run", side_effect=[RuntimeError("boom"), _build_full_result()]) as mock_run:
            response = self.client.post(
                "/v1/process-folder",
                json={"input_folder": str(self.temp_dir.name), "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total_files_found"], 2)
        self.assertEqual(payload["total_files_processed"], 1)
        self.assertEqual(payload["total_files_failed"], 1)
        self.assertEqual(len(payload["files"]), 2)
        statuses = [file_payload["status"] for file_payload in payload["files"]]
        self.assertIn("failed", statuses)
        self.assertIn("success", statuses)
        self.assertEqual(mock_run.call_count, 2)

    def test_unreadable_file_returns_400(self) -> None:
        file_path = self._write_pdf()
        with patch("api_service.service.Path.open", side_effect=OSError("permission denied")):
            response = self.client.post(
                "/v1/process",
                json={"file_path": str(file_path), "mode": "parse_only"},
            )

        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertEqual(payload["detail"]["error_code"], "file_unreadable")


if __name__ == "__main__":
    unittest.main()
