import { describe, expect, it } from 'vitest';
import type { ValidationReport } from './types/sdr';

describe('SDR Platform Frontend Types & Helpers', () => {
  it('validates ValidationReport structure', () => {
    const rep: ValidationReport = {
      test_id: 'VAL-TEST-001',
      timestamp: new Date().toISOString(),
      final_result: 'WARNING',
      original_file_hash: null,
      received_file_hash: null,
      metrics: {
        tx_packet_count: 10,
        rx_packet_count: 10,
        valid_packet_count: 10,
        crc_failures: 0,
        lost_packets: 0,
        per: 0,
        ber: 0,
        throughput_bps: 120000,
        latency_ms: 1.5,
        underruns: 0,
        overflows: 0,
      },
      tests: [],
      failure_diagnostics: [],
    };
    expect(rep.metrics.per).toBe(0);
    expect(rep.final_result).toBe('WARNING');
  });
});
