// Safe command execution. Uses `child_process.spawn` with shell:false to
// prevent shell interpolation / command injection.

import { spawn } from 'node:child_process';

export interface ExecOptions {
  cwd?: string;
  env?: NodeJS.ProcessEnv;
  /** Timeout in milliseconds. If exceeded, the child is killed and the promise rejects. */
  timeoutMs?: number;
  /** Max buffer for stdout/stderr in bytes. Default 10 MiB. */
  maxBuffer?: number;
  /**
   * Shell execution is intentionally disallowed at the type level to prevent
   * command injection. Passing `shell: true` must be a compile error.
   */
  shell?: false;
}

export interface ExecResult {
  stdout: string;
  stderr: string;
  code: number;
}

const DEFAULT_MAX_BUFFER = 10 * 1024 * 1024;

/**
 * Spawn a command with no shell. Rejects on non-zero exit, spawn error,
 * buffer overflow, or timeout.
 */
export function exec(
  command: string,
  args: ReadonlyArray<string>,
  options: ExecOptions = {},
): Promise<ExecResult> {
  const maxBuffer = options.maxBuffer ?? DEFAULT_MAX_BUFFER;

  return new Promise<ExecResult>((resolve, reject) => {
    let child;
    try {
      child = spawn(command, args as string[], {
        cwd: options.cwd,
        env: options.env,
        shell: false,
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch (err) {
      reject(err instanceof Error ? err : new Error(String(err)));
      return;
    }

    const stdoutChunks: Buffer[] = [];
    const stderrChunks: Buffer[] = [];
    let stdoutLen = 0;
    let stderrLen = 0;
    let settled = false;
    let timedOut = false;
    let timer: NodeJS.Timeout | undefined;

    const settle = (fn: () => void) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      fn();
    };

    if (options.timeoutMs !== undefined && options.timeoutMs > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        child.kill('SIGTERM');
        // Force kill shortly after if still running.
        setTimeout(() => {
          if (!child.killed) child.kill('SIGKILL');
        }, 200).unref();
      }, options.timeoutMs);
    }

    child.stdout?.on('data', (chunk: Buffer) => {
      stdoutLen += chunk.length;
      if (stdoutLen > maxBuffer) {
        child.kill('SIGKILL');
        settle(() => reject(new Error('exec: stdout exceeded maxBuffer')));
        return;
      }
      stdoutChunks.push(chunk);
    });

    child.stderr?.on('data', (chunk: Buffer) => {
      stderrLen += chunk.length;
      if (stderrLen > maxBuffer) {
        child.kill('SIGKILL');
        settle(() => reject(new Error('exec: stderr exceeded maxBuffer')));
        return;
      }
      stderrChunks.push(chunk);
    });

    child.on('error', (err) => {
      settle(() => reject(err));
    });

    child.on('close', (code, signal) => {
      const stdout = Buffer.concat(stdoutChunks).toString('utf8');
      const stderr = Buffer.concat(stderrChunks).toString('utf8');
      if (timedOut) {
        settle(() =>
          reject(
            new Error(
              `exec: command timed out after ${options.timeoutMs}ms: ${command}`,
            ),
          ),
        );
        return;
      }
      if (code === 0) {
        settle(() => resolve({ stdout, stderr, code: 0 }));
        return;
      }
      const exitLabel =
        code === null ? `signal ${signal ?? 'unknown'}` : `code ${code}`;
      // Truncate stderr in error messages to avoid leaking internal paths.
      const stderrSnippet = stderr ? stderr.trim().slice(0, 200) : '';
      settle(() =>
        reject(
          new Error(
            `exec: \`${command}\` failed with ${exitLabel}${stderrSnippet ? `: ${stderrSnippet}` : ''}`,
          ),
        ),
      );
    });
  });
}
