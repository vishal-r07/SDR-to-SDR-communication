"""Validation report exporters: JSON, CSV, HTML, and PDF."""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Any, Dict


def export_report_json(report: Dict[str, Any]) -> bytes:
    return json.dumps(report, indent=2).encode("utf-8")


def export_report_csv(report: Dict[str, Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["test_id", report.get("test_id")])
    writer.writerow(["timestamp", report.get("timestamp")])
    writer.writerow(["final_result", report.get("final_result")])
    writer.writerow(["original_file_hash", report.get("original_file_hash")])
    writer.writerow(["received_file_hash", report.get("received_file_hash")])
    writer.writerow([])
    writer.writerow(["Test ID", "Name", "Category", "State", "Duration (ms)", "Summary"])
    for t in report.get("tests", []):
        writer.writerow([t["id"], t["name"], t["category"], t["state"], t["duration_ms"], t["summary"]])
    return buf.getvalue().encode("utf-8")


def export_report_html(report: Dict[str, Any]) -> bytes:
    rows = "".join(
        f"<tr><td>{html.escape(str(t['id']))}</td>"
        f"<td>{html.escape(str(t['name']))}</td>"
        f"<td>{html.escape(str(t['category']))}</td>"
        f"<td><strong>{html.escape(str(t['state']))}</strong></td>"
        f"<td>{t['duration_ms']}</td>"
        f"<td>{html.escape(str(t['summary']))}</td></tr>"
        for t in report.get("tests", [])
    )
    m = report.get("metrics", {})
    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SDR Validation Report - {html.escape(str(report.get('test_id')))}</title>
<style>
  body {{ font-family: Segoe UI, sans-serif; background: #0f172a; color: #e2e8f0; margin: 24px; }}
  h1, h2 {{ color: #38bdf8; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 16px; }}
  th, td {{ border: 1px solid #334155; padding: 8px 10px; text-align: left; font-size: 13px; }}
  th {{ background: #1e293b; }}
  .badge {{ padding: 4px 10px; border-radius: 4px; background: #1e293b; font-weight: bold; }}
</style>
</head>
<body>
  <h1>Dual-SDR Validation Report</h1>
  <p><strong>Test ID:</strong> {html.escape(str(report.get('test_id')))} |
     <strong>Timestamp:</strong> {html.escape(str(report.get('timestamp')))} |
     <strong>Final Result:</strong> <span class="badge">{html.escape(str(report.get('final_result')))}</span></p>
  <h2>Metrics</h2>
  <p>TX Packets: {m.get('tx_packet_count')} | RX Packets: {m.get('rx_packet_count')} |
     Valid: {m.get('valid_packet_count')} | CRC Failures: {m.get('crc_failures')} |
     PER: {m.get('per')} | BER: {m.get('ber')} | Throughput: {m.get('throughput_bps')} bps</p>
  <h2>Test Results</h2>
  <table>
    <thead><tr><th>ID</th><th>Test</th><th>Category</th><th>State</th><th>Duration (ms)</th><th>Summary</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</body>
</html>"""
    return doc.encode("utf-8")


def export_report_pdf(report: Dict[str, Any]) -> bytes:
    html_bytes = export_report_html(report)
    try:
        from weasyprint import HTML  # type: ignore
        return HTML(string=html_bytes.decode("utf-8")).write_pdf()
    except Exception as exc:
        raise RuntimeError(f"PDF export unavailable (weasyprint error): {exc}") from exc
