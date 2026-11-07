import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

// Mock exec, deps, disk, and url BEFORE importing the command under test.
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
vi.mock('../../src/lib/disk', () => ({
  ensureFreeSpace: vi.fn(async () => {}),
  getFreeSpace: vi.fn(async () => 10_000_000_000),
}));
vi.mock('../../src/lib/url', () => ({
  isAllowedUrl: vi.fn(() => true),
  resolveToolForUrl: vi.fn(() => 'yt-dlp'),
  normalizeS3Url: vi.fn((url: string) => url),
  sanitizeStderr: vi.fn((s: string) => s),
}));

import { handleFetch } from '../../src/commands/fetch';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';
import { resolveToolForUrl, normalizeS3Url, sanitizeStderr } from '../../src/lib/url';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);
const mockedResolveToolForUrl = vi.mocked(resolveToolForUrl);
const mockedNormalizeS3Url = vi.mocked(normalizeS3Url);
const mockedSanitizeStderr = vi.mocked(sanitizeStderr);

function makeOkExec() {
  return async () => ({
    stdout: '',
    stderr: '',
    code: 0,
  });
}

describe('handleFetch', () => {
  let tmpDir: string;

  beforeEach(() => {
    mockedExec.mockReset();
    mockedEnsureDeps.mockReset();
    mockedEnsureDeps.mockImplementation(async (bins: ReadonlyArray<string>) => {
      const resolved: Record<string, string> = {};
      for (const b of bins) resolved[b] = b;
      return resolved;
    });
    mockedResolveToolForUrl.mockReset();
    mockedResolveToolForUrl.mockReturnValue('yt-dlp');
    mockedNormalizeS3Url.mockReset();
    mockedNormalizeS3Url.mockImplementation((url: string) => url);
    mockedSanitizeStderr.mockReset();
    mockedSanitizeStderr.mockImplementation((s: string) => s);

    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-fetch-test-'));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('rejects invalid input (missing url)', async () => {
    await expect(handleFetch({})).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('selects yt-dlp for YouTube URL and passes correct args', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());
    mockedResolveToolForUrl.mockReturnValue('yt-dlp');

    const outputPath = path.join(tmpDir, 'output.mp4');
    await handleFetch({
      url: 'https://www.youtube.com/watch?v=abc123',
      output: outputPath,
    });

    expect(mockedExec).toHaveBeenCalledTimes(1);
    const call = mockedExec.mock.calls[0]!;
    expect(call[0]).toBe('yt-dlp');
    const args = call[1] as readonly string[];
    expect(args).toContain('--no-playlist');
    expect(args).toContain('--merge-output-format');
    expect(args).toContain('mp4');

    // URL must come after '--' separator for safety
    const dashDashIdx = args.indexOf('--');
    expect(dashDashIdx).toBeGreaterThan(-1);
    const urlIdx = args.indexOf('https://www.youtube.com/watch?v=abc123');
    expect(urlIdx).toBeGreaterThan(dashDashIdx);
  });

  it('selects aws for S3 URL and applies normalizeS3Url', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());
    mockedResolveToolForUrl.mockReturnValue('aws');
    mockedNormalizeS3Url.mockReturnValue('s3://bucket/key.mp4');

    const outputPath = path.join(tmpDir, 'output.mp4');
    await handleFetch({
      url: 'https://bucket.s3.amazonaws.com/key.mp4',
      output: outputPath,
    });

    expect(mockedNormalizeS3Url).toHaveBeenCalledWith(
      'https://bucket.s3.amazonaws.com/key.mp4',
    );
    expect(mockedExec).toHaveBeenCalledTimes(1);
    const call = mockedExec.mock.calls[0]!;
    expect(call[0]).toBe('aws');
  });

  it('uses default output path when output not provided', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    const result = await handleFetch({
      url: 'https://www.youtube.com/watch?v=abc123',
    });

    expect(result.output_path).toMatch(/out_fetch_\d+\.mp4$/);
  });

  it('rejects when output file exists and force=false', async () => {
    const outputPath = path.join(tmpDir, 'existing.mp4');
    fs.writeFileSync(outputPath, 'already exists');

    await expect(
      handleFetch({
        url: 'https://www.youtube.com/watch?v=abc123',
        output: outputPath,
        force: false,
      }),
    ).rejects.toThrow(/already exists|overwrite/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('allows overwrite when force=true', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    const outputPath = path.join(tmpDir, 'existing.mp4');
    fs.writeFileSync(outputPath, 'already exists');

    const result = await handleFetch({
      url: 'https://www.youtube.com/watch?v=abc123',
      output: outputPath,
      force: true,
    });

    expect(result.status).toBe('ok');
    expect(mockedExec).toHaveBeenCalledTimes(1);
  });

  it('propagates ensureDeps failure without calling exec', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: yt-dlp'),
    );

    await expect(
      handleFetch({ url: 'https://www.youtube.com/watch?v=abc123' }),
    ).rejects.toThrow(/yt-dlp/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('cleans up incomplete file on exec error', async () => {
    const outputPath = path.join(tmpDir, 'partial.mp4');
    // Simulate: exec creates the file then fails
    mockedExec.mockImplementationOnce(async () => {
      fs.writeFileSync(outputPath, 'partial data');
      throw new Error('download failed');
    });

    await expect(
      handleFetch({
        url: 'https://www.youtube.com/watch?v=abc123',
        output: outputPath,
      }),
    ).rejects.toThrow(/download failed/i);

    // The incomplete file should have been cleaned up
    expect(fs.existsSync(outputPath)).toBe(false);
  });

  it('passes timeoutMs 600_000 to exec', async () => {
    mockedExec.mockImplementationOnce(makeOkExec());

    await handleFetch({
      url: 'https://www.youtube.com/watch?v=abc123',
      output: path.join(tmpDir, 'out.mp4'),
    });

    const call = mockedExec.mock.calls[0]!;
    const opts = call[2] as { timeoutMs?: number } | undefined;
    expect(opts?.timeoutMs).toBe(600_000);
  });

  it('calls sanitizeStderr on exec failure', async () => {
    mockedExec.mockRejectedValueOnce(new Error('stderr: secret stuff'));

    await expect(
      handleFetch({
        url: 'https://www.youtube.com/watch?v=abc123',
        output: path.join(tmpDir, 'out.mp4'),
      }),
    ).rejects.toThrow();

    expect(mockedSanitizeStderr).toHaveBeenCalled();
  });
});
