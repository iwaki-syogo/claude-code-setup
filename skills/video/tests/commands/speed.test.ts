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

import { handleSpeed, buildAtempoChain } from '../../src/commands/speed';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);

// Probe fixtures.
const PROBE_WITH_AUDIO = {
  streams: [
    { codec_type: 'video' },
    { codec_type: 'audio' },
  ],
  format: { duration: '60.0' },
};

const PROBE_NO_AUDIO = {
  streams: [
    { codec_type: 'video' },
  ],
  format: { duration: '60.0' },
};

function mockProbeAndFfmpeg(probeJson: unknown) {
  // First call = ffprobe, second call = ffmpeg
  mockedExec
    .mockResolvedValueOnce({
      stdout: JSON.stringify(probeJson),
      stderr: '',
      code: 0,
    })
    .mockResolvedValueOnce({
      stdout: '',
      stderr: '',
      code: 0,
    });
}

describe('buildAtempoChain', () => {
  it('returns atempo=1.5 for rate=1.5', () => {
    expect(buildAtempoChain(1.5)).toBe('atempo=1.5');
  });

  it('returns atempo=2.0 for rate=2.0', () => {
    expect(buildAtempoChain(2.0)).toBe('atempo=2.0');
  });

  it('returns atempo=0.5 for rate=0.5', () => {
    expect(buildAtempoChain(0.5)).toBe('atempo=0.5');
  });

  it('chains atempo=0.5,atempo=0.5 for rate=0.25', () => {
    expect(buildAtempoChain(0.25)).toBe('atempo=0.5,atempo=0.5');
  });

  it('chains atempo=2.0,atempo=1.5 for rate=3.0', () => {
    expect(buildAtempoChain(3.0)).toBe('atempo=2.0,atempo=1.5');
  });

  it('chains atempo=2.0,atempo=2.0 for rate=4.0', () => {
    expect(buildAtempoChain(4.0)).toBe('atempo=2.0,atempo=2.0');
  });

  it('returns atempo=1.0 for rate=1.0 (no-op speed)', () => {
    expect(buildAtempoChain(1.0)).toBe('atempo=1.0');
  });
});

describe('handleSpeed', () => {
  let tmpFile: string;
  let tmpDir: string;

  beforeEach(() => {
    mockedExec.mockReset();
    mockedEnsureDeps.mockReset();
    mockedEnsureDeps.mockImplementation(async (bins: ReadonlyArray<string>) => {
      const resolved: Record<string, string> = {};
      for (const b of bins) resolved[b] = b;
      return resolved;
    });

    // Create a real temp file so existence check passes.
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-speed-test-'));
    tmpFile = path.join(tmpDir, 'sample.mp4');
    fs.writeFileSync(tmpFile, 'fake video bytes');
  });

  // --- Validation ---

  it('rejects invalid input (missing path)', async () => {
    await expect(handleSpeed({ rate: 1.5 })).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects rate out of range (too low: 0.1)', async () => {
    await expect(
      handleSpeed({ path: tmpFile, rate: 0.1 }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects rate out of range (too high: 5.0)', async () => {
    await expect(
      handleSpeed({ path: tmpFile, rate: 5.0 }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects path traversal', async () => {
    await expect(
      handleSpeed({ path: '../evil.mp4', rate: 1.5 }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('throws when file not found', async () => {
    await expect(
      handleSpeed({ path: '/nonexistent/missing-xyz.mp4', rate: 1.5 }),
    ).rejects.toThrow(/not found|does not exist|ENOENT/i);
  });

  // --- Output file handling ---

  it('generates default output name pattern', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    const result = await handleSpeed({ path: tmpFile, rate: 1.5 });

    expect(result.output_path).toMatch(/out_speed_\d+\.mp4$/);
  });

  it('errors when output file exists without force', async () => {
    const existingOutput = path.join(tmpDir, 'existing.mp4');
    fs.writeFileSync(existingOutput, 'existing content');

    await expect(
      handleSpeed({ path: tmpFile, rate: 1.5, output: existingOutput }),
    ).rejects.toThrow(/exist|overwrite/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('allows overwrite with force=true', async () => {
    const existingOutput = path.join(tmpDir, 'existing.mp4');
    fs.writeFileSync(existingOutput, 'existing content');
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    const result = await handleSpeed({
      path: tmpFile,
      rate: 1.5,
      output: existingOutput,
      force: true,
    });

    expect(result.status).toBe('ok');
    expect(result.output_path).toBe(existingOutput);

    // Must pass -y to ffmpeg when force is true, before -i.
    const ffmpegCall = mockedExec.mock.calls[1]!;
    const args = ffmpegCall[1] as string[];
    expect(args).toContain('-y');
    const yIdx = args.indexOf('-y');
    const iIdx = args.indexOf('-i');
    expect(yIdx).toBeLessThan(iIdx);
  });

  // --- Happy path with audio ---

  it('happy path rate=1.5 with audio: filter_complex includes setpts, atempo, loudnorm', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    const result = await handleSpeed({ path: tmpFile, rate: 1.5 });

    expect(result.status).toBe('ok');

    // Second exec call = ffmpeg
    const ffmpegCall = mockedExec.mock.calls[1]!;
    expect(ffmpegCall[0]).toBe('ffmpeg');
    const args = ffmpegCall[1] as string[];

    // Should use -filter_complex for audio+video
    const fcIdx = args.indexOf('-filter_complex');
    expect(fcIdx).toBeGreaterThan(-1);
    const filterStr = args[fcIdx + 1]!;

    expect(filterStr).toContain('setpts=PTS/1.5');
    expect(filterStr).toContain('atempo=1.5');
    expect(filterStr).toContain('loudnorm=I=-16:TP=-1.5:LRA=11');

    // Should map both streams
    expect(args).toContain('-map');
    expect(args.join(' ')).toContain('[v]');
    expect(args.join(' ')).toContain('[a]');
  });

  // --- Happy path without audio ---

  it('happy path rate=2.0 without audio: uses -vf setpts and -an, no atempo', async () => {
    mockProbeAndFfmpeg(PROBE_NO_AUDIO);

    const result = await handleSpeed({ path: tmpFile, rate: 2.0 });

    expect(result.status).toBe('ok');

    const ffmpegCall = mockedExec.mock.calls[1]!;
    const args = ffmpegCall[1] as string[];

    // Should use -vf for video-only
    const vfIdx = args.indexOf('-vf');
    expect(vfIdx).toBeGreaterThan(-1);
    expect(args[vfIdx + 1]).toContain('setpts=PTS/2');

    // Should have -an flag and no atempo
    expect(args).toContain('-an');
    expect(args.join(' ')).not.toContain('atempo');
  });

  // --- Atempo chain verification in full pipeline ---

  it('rate=0.25: atempo chain is atempo=0.5,atempo=0.5', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    await handleSpeed({ path: tmpFile, rate: 0.25 });

    const ffmpegCall = mockedExec.mock.calls[1]!;
    const args = ffmpegCall[1] as string[];
    const fcIdx = args.indexOf('-filter_complex');
    const filterStr = args[fcIdx + 1]!;

    expect(filterStr).toContain('atempo=0.5,atempo=0.5');
  });

  it('rate=4.0: atempo chain is atempo=2.0,atempo=2.0', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    await handleSpeed({ path: tmpFile, rate: 4.0 });

    const ffmpegCall = mockedExec.mock.calls[1]!;
    const args = ffmpegCall[1] as string[];
    const fcIdx = args.indexOf('-filter_complex');
    const filterStr = args[fcIdx + 1]!;

    expect(filterStr).toContain('atempo=2.0,atempo=2.0');
  });

  it('rate=3.0: atempo chain is atempo=2.0,atempo=1.5', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    await handleSpeed({ path: tmpFile, rate: 3.0 });

    const ffmpegCall = mockedExec.mock.calls[1]!;
    const args = ffmpegCall[1] as string[];
    const fcIdx = args.indexOf('-filter_complex');
    const filterStr = args[fcIdx + 1]!;

    expect(filterStr).toContain('atempo=2.0,atempo=1.5');
  });

  // --- Duration calculation ---

  it('computes correct duration_sec (original / rate)', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    const result = await handleSpeed({ path: tmpFile, rate: 1.5 });

    // 60.0 / 1.5 = 40.0
    expect(result.duration_sec).toBe(40);
  });

  // --- ensureDeps propagation ---

  it('propagates ensureDeps failure without calling exec', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: ffmpeg'),
    );

    await expect(
      handleSpeed({ path: tmpFile, rate: 1.5 }),
    ).rejects.toThrow(/ffmpeg/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  // --- exec args safety ---

  it('calls exec with args array (shell:false enforced by type)', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    await handleSpeed({ path: tmpFile, rate: 1.5 });

    // Both ffprobe and ffmpeg calls should use array args
    for (const call of mockedExec.mock.calls) {
      expect(Array.isArray(call[1])).toBe(true);
      const opts = call[2];
      if (opts !== undefined) {
        expect((opts as { shell?: unknown }).shell).not.toBe(true);
      }
    }
  });

  it('invokes ensureDeps for both ffmpeg and ffprobe', async () => {
    mockProbeAndFfmpeg(PROBE_WITH_AUDIO);

    await handleSpeed({ path: tmpFile, rate: 1.5 });

    expect(mockedEnsureDeps).toHaveBeenCalledTimes(1);
    const deps = mockedEnsureDeps.mock.calls[0]![0] as readonly string[];
    expect(deps).toContain('ffmpeg');
    expect(deps).toContain('ffprobe');
  });
});
