import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

// Mock exec, deps, and url BEFORE importing the command under test.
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
vi.mock('../../src/lib/destination', () => ({
  resolveToolForDestination: vi.fn(() => 'aws'),
  parseDestination: vi.fn((dest: string) => ({
    tool: 'aws' as const,
    bucket: 'bucket',
    key: 'key',
    raw: dest,
  })),
}));
vi.mock('../../src/lib/url', () => ({
  sanitizeStderr: vi.fn((s: string) => s),
}));

import { handleUpload } from '../../src/commands/upload';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';
import { resolveToolForDestination } from '../../src/lib/destination';
import { sanitizeStderr } from '../../src/lib/url';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);
const mockedResolveToolForDestination = vi.mocked(resolveToolForDestination);
const mockedSanitizeStderr = vi.mocked(sanitizeStderr);

function makeOkExec() {
  return async () => ({
    stdout: '',
    stderr: '',
    code: 0,
  });
}

describe('handleUpload', () => {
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
    mockedResolveToolForDestination.mockReset();
    mockedResolveToolForDestination.mockReturnValue('aws');
    mockedSanitizeStderr.mockReset();
    mockedSanitizeStderr.mockImplementation((s: string) => s);

    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-upload-test-'));
    tmpFile = path.join(tmpDir, 'sample.mp4');
    fs.writeFileSync(tmpFile, 'fake video bytes');
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('rejects invalid input (missing path)', async () => {
    await expect(
      handleUpload({ destination: 's3://bucket/key' }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects path traversal', async () => {
    await expect(
      handleUpload({
        path: '../../../etc/passwd',
        destination: 's3://bucket/key',
      }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('throws when file not found', async () => {
    await expect(
      handleUpload({
        path: '/nonexistent/definitely/missing-xyz.mp4',
        destination: 's3://bucket/key',
      }),
    ).rejects.toThrow(/not found|does not exist|ENOENT/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('selects aws for S3 destination with default private ACL', async () => {
    // First call: upload, second call: verification (head-object)
    mockedExec
      .mockImplementationOnce(makeOkExec())
      .mockImplementationOnce(makeOkExec());
    mockedResolveToolForDestination.mockReturnValue('aws');

    const result = await handleUpload({
      path: tmpFile,
      destination: 's3://my-bucket/video.mp4',
    });

    expect(result.status).toBe('ok');
    expect(mockedExec).toHaveBeenCalled();
    const uploadCall = mockedExec.mock.calls[0]!;
    expect(uploadCall[0]).toBe('aws');
    const args = uploadCall[1] as readonly string[];
    // Default is private, so --acl public-read should NOT be present
    expect(args).not.toContain('public-read');
  });

  it('passes --acl public-read when public: true for S3', async () => {
    mockedExec
      .mockImplementationOnce(makeOkExec())
      .mockImplementationOnce(makeOkExec());
    mockedResolveToolForDestination.mockReturnValue('aws');

    await handleUpload({
      path: tmpFile,
      destination: 's3://my-bucket/video.mp4',
      public: true,
    });

    const uploadCall = mockedExec.mock.calls[0]!;
    const args = uploadCall[1] as readonly string[];
    expect(args).toContain('--acl');
    expect(args).toContain('public-read');
  });

  it('selects rclone for Drive destination without ACL', async () => {
    mockedExec
      .mockImplementationOnce(makeOkExec())
      .mockImplementationOnce(makeOkExec());
    mockedResolveToolForDestination.mockReturnValue('rclone');

    const result = await handleUpload({
      path: tmpFile,
      destination: 'drive:uploads/video.mp4',
    });

    expect(result.status).toBe('ok');
    const uploadCall = mockedExec.mock.calls[0]!;
    expect(uploadCall[0]).toBe('rclone');
    const args = uploadCall[1] as readonly string[];
    // Drive does not support ACL
    expect(args).not.toContain('--acl');
  });

  it('propagates ensureDeps failure without calling exec', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: aws'),
    );

    await expect(
      handleUpload({
        path: tmpFile,
        destination: 's3://bucket/key',
      }),
    ).rejects.toThrow(/aws/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('performs lightweight verification after upload (head-object for S3)', async () => {
    mockedExec
      .mockImplementationOnce(makeOkExec()) // upload
      .mockImplementationOnce(makeOkExec()); // verification
    mockedResolveToolForDestination.mockReturnValue('aws');

    await handleUpload({
      path: tmpFile,
      destination: 's3://my-bucket/video.mp4',
    });

    // Should have at least 2 exec calls: upload + verification
    expect(mockedExec.mock.calls.length).toBeGreaterThanOrEqual(2);
    const verifyCall = mockedExec.mock.calls[1]!;
    const args = verifyCall[1] as readonly string[];
    // Verification should use head-object or similar
    expect(args.some((a) => a.includes('head-object') || a.includes('lsf'))).toBe(true);
  });

  it('adds warning instead of throwing when verification fails', async () => {
    mockedExec
      .mockImplementationOnce(makeOkExec()) // upload
      .mockRejectedValueOnce(new Error('head-object failed')); // verification
    mockedResolveToolForDestination.mockReturnValue('aws');

    const result = await handleUpload({
      path: tmpFile,
      destination: 's3://my-bucket/video.mp4',
    });

    // Should succeed but with a warning
    expect(result.status).toBe('ok');
    expect(result.warnings.length).toBeGreaterThan(0);
  });

  it('calls sanitizeStderr on errors', async () => {
    mockedExec.mockRejectedValueOnce(new Error('secret error'));

    await expect(
      handleUpload({
        path: tmpFile,
        destination: 's3://bucket/key',
      }),
    ).rejects.toThrow();

    expect(mockedSanitizeStderr).toHaveBeenCalled();
  });
});
