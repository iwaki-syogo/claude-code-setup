import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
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

import { handleCut } from '../../src/commands/cut';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);

function makeOkExec() {
  return async () => ({
    stdout: '',
    stderr: '',
    code: 0,
  });
}

describe('handleCut', () => {
  let tmpDir: string;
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
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-cut-test-'));
    tmpFile = path.join(tmpDir, 'sample.mp4');
    fs.writeFileSync(tmpFile, 'fake video bytes');
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('rejects invalid input (missing path)', async () => {
    await expect(handleCut({ from: '00:00:00', to: '00:01:00' })).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects path traversal', async () => {
    await expect(
      handleCut({ path: '../evil.mp4', from: '00:00:00', to: '00:01:00' }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('throws when file not found', async () => {
    await expect(
      handleCut({
        path: '/nonexistent/definitely/missing-xyz.mp4',
        from: '00:00:00',
        to: '00:01:00',
      }),
    ).rejects.toThrow(/not found|does not exist|ENOENT/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects when from >= to', async () => {
    await expect(
      handleCut({ path: tmpFile, from: '00:01:00', to: '00:00:30' }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects when from equals to', async () => {
    await expect(
      handleCut({ path: tmpFile, from: '00:01:00', to: '00:01:00' }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('returns correct result on happy path', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    const outputPath = path.join(tmpDir, 'output.mp4');
    const result = await handleCut({
      path: tmpFile,
      from: '00:00:10',
      to: '00:01:10',
      output: outputPath,
    });

    expect(result).toEqual({
      status: 'ok',
      output_path: outputPath,
      duration_sec: 60,
      warnings: [],
    });
  });

  it('calls ffmpeg with correct args (shell:false enforced by type)', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    const outputPath = path.join(tmpDir, 'output.mp4');
    await handleCut({
      path: tmpFile,
      from: '00:00:05',
      to: '00:00:15',
      output: outputPath,
    });

    expect(mockedExec).toHaveBeenCalledTimes(1);
    const call = mockedExec.mock.calls[0]!;
    expect(call[0]).toBe('ffmpeg');
    expect(Array.isArray(call[1])).toBe(true);

    const args = call[1] as readonly string[];
    expect(args).toContain('-nostdin');
    expect(args).toContain('-i');
    expect(args).toContain(tmpFile);
    expect(args).toContain('-ss');
    expect(args).toContain('00:00:05');
    expect(args).toContain('-to');
    expect(args).toContain('00:00:15');
    expect(args).toContain('-c');
    expect(args).toContain('copy');
    expect(args).toContain('-avoid_negative_ts');
    expect(args).toContain('make_zero');
    expect(args).toContain(outputPath);

    // No shell option should be passed.
    const opts = call[2];
    if (opts !== undefined) {
      expect((opts as { shell?: unknown }).shell).not.toBe(true);
    }
  });

  it('uses default output name when output not provided', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    const result = await handleCut({
      path: tmpFile,
      from: '00:00:00',
      to: '00:00:30',
    });

    // Default output follows the pattern: ./out_cut_<timestamp>.mp4
    expect(result.output_path).toMatch(/out_cut_\d+\.mp4$/);
  });

  it('throws when output file already exists without force', async () => {
    const outputPath = path.join(tmpDir, 'existing_output.mp4');
    fs.writeFileSync(outputPath, 'already exists');

    await expect(
      handleCut({
        path: tmpFile,
        from: '00:00:00',
        to: '00:00:30',
        output: outputPath,
      }),
    ).rejects.toThrow(/already exists|overwrite/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('allows overwrite when force is true', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    const outputPath = path.join(tmpDir, 'existing_output.mp4');
    fs.writeFileSync(outputPath, 'already exists');

    const result = await handleCut({
      path: tmpFile,
      from: '00:00:00',
      to: '00:00:30',
      output: outputPath,
      force: true,
    });

    expect(result.status).toBe('ok');
    expect(result.output_path).toBe(outputPath);
    expect(mockedExec).toHaveBeenCalledTimes(1);

    // Must pass -y to ffmpeg when force is true.
    const args = mockedExec.mock.calls[0]![1] as string[];
    expect(args).toContain('-y');
  });

  it('does not pass -y when force is not set', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    await handleCut({
      path: tmpFile,
      from: '00:00:00',
      to: '00:00:30',
    });

    const args = mockedExec.mock.calls[0]![1] as string[];
    expect(args).not.toContain('-y');
  });

  it('propagates ensureDeps failure without calling exec', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: ffmpeg'),
    );

    await expect(
      handleCut({
        path: tmpFile,
        from: '00:00:00',
        to: '00:00:30',
      }),
    ).rejects.toThrow(/ffmpeg/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('invokes ensureDeps for ffmpeg before running exec', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    await handleCut({
      path: tmpFile,
      from: '00:00:00',
      to: '00:00:30',
    });

    expect(mockedEnsureDeps).toHaveBeenCalledTimes(1);
    const deps = mockedEnsureDeps.mock.calls[0]![0] as readonly string[];
    expect(deps).toContain('ffmpeg');
  });
});
