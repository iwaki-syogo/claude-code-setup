// Tests for src/cli.ts.
//
// Contract:
//   - cli.ts exports `runCli(argv: string[]): Promise<number>` (exit code).
//   - Dispatches the 4 subcommands: info, extract-frames, transcribe, understand.
//   - Each subcommand calls the corresponding handler from src/commands/*.
//   - Arguments after the subcommand are a single JSON string (input payload).
//     (If the implementer picks a different parsing scheme, they should update
//      the helper `buildArgv` below, but the asserted handler-call semantics
//      must still hold.)
//   - Unknown subcommand → exit code 1 and emits an error JSON to stderr/stdout.
//   - --help → exit code 0 and lists all 4 subcommand names.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// ---------- mocks: one per command module ---------------------------------

const infoHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'info',
}));
const framesHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'frames',
}));
const transcribeHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'transcribe',
}));
const understandHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'understand',
}));

vi.mock('../src/commands/info.js', () => ({
  handleInfo: (...args: unknown[]) => infoHandler(...args),
}));
vi.mock('../src/commands/frames.js', () => ({
  handleFrames: (...args: unknown[]) => framesHandler(...args),
}));
vi.mock('../src/commands/transcribe.js', () => ({
  runTranscribe: (...args: unknown[]) => transcribeHandler(...args),
}));
vi.mock('../src/commands/understand.js', () => ({
  runUnderstand: (...args: unknown[]) => understandHandler(...args),
}));

// ---------- import under test ---------------------------------------------

import { runCli } from '../src/cli.js';

// ---------- scaffolding ----------------------------------------------------

let stdoutChunks: string[] = [];
let stderrChunks: string[] = [];
let writeSpy: ReturnType<typeof vi.spyOn>;
let errSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  stdoutChunks = [];
  stderrChunks = [];
  writeSpy = vi
    .spyOn(process.stdout, 'write')
    .mockImplementation((chunk: unknown) => {
      stdoutChunks.push(
        typeof chunk === 'string' ? chunk : String(chunk),
      );
      return true;
    });
  errSpy = vi
    .spyOn(process.stderr, 'write')
    .mockImplementation((chunk: unknown) => {
      stderrChunks.push(
        typeof chunk === 'string' ? chunk : String(chunk),
      );
      return true;
    });
});

afterEach(() => {
  writeSpy.mockRestore();
  errSpy.mockRestore();
  vi.clearAllMocks();
});

function stdoutText(): string {
  return stdoutChunks.join('');
}
function stderrText(): string {
  return stderrChunks.join('');
}

// ---------- tests ----------------------------------------------------------

describe('runCli — dispatch', () => {
  it('routes `info` to handleInfo with parsed JSON payload', async () => {
    const payload = { path: '/tmp/x.mp4' };
    const code = await runCli(['info', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(infoHandler).toHaveBeenCalledTimes(1);
    const arg = infoHandler.mock.calls[0][0];
    expect(arg).toEqual(payload);
  });

  it('routes `extract-frames` to handleFrames', async () => {
    const payload = { path: '/tmp/x.mp4', count: 3 };
    const code = await runCli(['extract-frames', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(framesHandler).toHaveBeenCalledTimes(1);
    expect(framesHandler.mock.calls[0][0]).toEqual(payload);
  });

  it('routes `transcribe` to runTranscribe', async () => {
    const payload = { path: '/tmp/x.mp4', format: 'srt' };
    const code = await runCli(['transcribe', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(transcribeHandler).toHaveBeenCalledTimes(1);
    expect(transcribeHandler.mock.calls[0][0]).toEqual(payload);
  });

  it('routes `understand` to runUnderstand', async () => {
    const payload = { path: '/tmp/x.mp4' };
    const code = await runCli(['understand', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(understandHandler).toHaveBeenCalledTimes(1);
    expect(understandHandler.mock.calls[0][0]).toEqual(payload);
  });
});

describe('runCli — errors', () => {
  it('returns exit code 1 for an unknown subcommand', async () => {
    const code = await runCli(['bogus', '{}']);
    expect(code).toBe(1);
    // Error JSON must be emitted somewhere (stdout or stderr).
    const out = stdoutText() + stderrText();
    expect(out.length).toBeGreaterThan(0);
    // Should look like JSON with an error field.
    expect(out).toMatch(/"error"|"status"\s*:\s*"error"/);
  });

  it('returns exit code 1 when payload JSON is malformed', async () => {
    const code = await runCli(['info', '{not json']);
    expect(code).toBe(1);
    expect(infoHandler).not.toHaveBeenCalled();
  });

  it('returns exit code 1 when no subcommand is given', async () => {
    const code = await runCli([]);
    expect(code).toBe(1);
  });
});

describe('runCli — help', () => {
  it('--help lists all four subcommand names and exits 0', async () => {
    const code = await runCli(['--help']);
    expect(code).toBe(0);
    const out = stdoutText() + stderrText();
    expect(out).toMatch(/info/);
    expect(out).toMatch(/extract-frames/);
    expect(out).toMatch(/transcribe/);
    expect(out).toMatch(/understand/);
  });
});
