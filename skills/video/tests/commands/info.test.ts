import { describe, it, expect, beforeEach, vi } from 'vitest';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

// Mock exec and deps BEFORE importing the command under test.
vi.mock('../../src/lib/exec', () => ({
  exec: vi.fn(),
}));
vi.mock('../../src/lib/deps', () => ({
  ensureDeps: vi.fn(async (bins: ReadonlyArray<string>) => {
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  }),
}));

import { handleInfo } from '../../src/commands/info';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);

// Minimal realistic ffprobe JSON payload.
const FFPROBE_JSON = {
  streams: [
    {
      index: 0,
      codec_type: 'video',
      codec_name: 'h264',
      width: 1920,
      height: 1080,
      r_frame_rate: '30/1',
      duration: '12.345',
    },
    {
      index: 1,
      codec_type: 'audio',
      codec_name: 'aac',
      sample_rate: '48000',
      channels: 2,
    },
  ],
  format: {
    filename: 'sample.mp4',
    nb_streams: 2,
    format_name: 'mov,mp4,m4a,3gp,3g2,mj2',
    duration: '12.345',
    size: '123456',
    bit_rate: '80000',
  },
};

function makeOkExec(json: unknown) {
  return async () => ({
    stdout: JSON.stringify(json),
    stderr: '',
    code: 0,
  });
}

describe('handleInfo', () => {
  let tmpFile: string;

  beforeEach(() => {
    mockedExec.mockReset();
    mockedEnsureDeps.mockReset();
    mockedEnsureDeps.mockImplementation(async (bins: ReadonlyArray<string>) => {
      const resolved: Record<string, string> = {};
      for (const b of bins) resolved[b] = b;
      return resolved;
    });

    // Create a real temp file so existence check passes.
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-info-test-'));
    tmpFile = path.join(dir, 'sample.mp4');
    fs.writeFileSync(tmpFile, 'fake video bytes');
  });

  it('rejects invalid input (Zod violation: missing path)', async () => {
    await expect(handleInfo({})).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects invalid input (Zod violation: path with null byte)', async () => {
    await expect(handleInfo({ path: 'foo\u0000bar.mp4' })).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects invalid input (Zod violation: path traversal)', async () => {
    await expect(handleInfo({ path: '../evil.mp4' })).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('throws an explicit error when the file does not exist', async () => {
    await expect(
      handleInfo({ path: '/nonexistent/definitely/missing-xyz.mp4' }),
    ).rejects.toThrow(/not found|does not exist|ENOENT/i);
  });

  it('returns normalized result on happy path', async () => {
    mockedExec.mockImplementationOnce(makeOkExec(FFPROBE_JSON));

    const result = await handleInfo({ path: tmpFile });

    expect(result).toEqual({
      status: 'ok',
      output_path: null,
      duration_sec: 12.345,
      warnings: [],
      data: FFPROBE_JSON,
    });
  });

  it('calls exec with ffprobe and args array (shell:false enforced by type)', async () => {
    mockedExec.mockImplementationOnce(makeOkExec(FFPROBE_JSON));

    await handleInfo({ path: tmpFile });

    expect(mockedExec).toHaveBeenCalledTimes(1);
    const call = mockedExec.mock.calls[0]!;
    expect(call[0]).toBe('ffprobe');
    expect(Array.isArray(call[1])).toBe(true);
    const args = call[1] as readonly string[];
    // ffprobe must be asked for JSON output covering format + streams.
    expect(args).toContain('-print_format');
    expect(args).toContain('json');
    expect(args).toContain('-show_format');
    expect(args).toContain('-show_streams');
    // The target path must be passed as its own argv element (not concatenated).
    expect(args).toContain(tmpFile);
    // No `shell` option should be passed; exec type forbids shell:true anyway.
    const opts = call[2];
    if (opts !== undefined) {
      expect((opts as { shell?: unknown }).shell).not.toBe(true);
    }
  });

  it('invokes ensureDeps for ffprobe before running exec', async () => {
    mockedExec.mockImplementationOnce(makeOkExec(FFPROBE_JSON));

    await handleInfo({ path: tmpFile });

    expect(mockedEnsureDeps).toHaveBeenCalledTimes(1);
    const deps = mockedEnsureDeps.mock.calls[0]![0] as readonly string[];
    expect(deps).toContain('ffprobe');
  });

  it('propagates ensureDeps failure without calling exec', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: ffprobe'),
    );

    await expect(handleInfo({ path: tmpFile })).rejects.toThrow(
      /ffprobe/i,
    );
    expect(mockedExec).not.toHaveBeenCalled();
  });
});
