import { describe, it, expect } from 'vitest';
import { exec } from '../../src/lib/exec';

describe('exec', () => {
  it('runs a command without a shell and captures stdout', async () => {
    const result = await exec('echo', ['hi']);
    expect(result.stdout).toBe('hi\n');
    expect(result.code).toBe(0);
  });

  it('rejects when the command exits with a non-zero code', async () => {
    await expect(exec('false', [])).rejects.toThrow();
  });

  it('rejects when the command does not exist', async () => {
    await expect(
      exec('this-command-definitely-does-not-exist-xyz', []),
    ).rejects.toThrow();
  });

  it('rejects when the command exceeds the timeout', async () => {
    await expect(
      exec('sleep', ['5'], { timeoutMs: 50 }),
    ).rejects.toThrow(/timeout|timed out/i);
  });

  it('does not interpret shell metacharacters (shell:false)', async () => {
    // With shell:false, `;` is just an argument to echo, not a command
    // separator. So running `echo "hi; rm -rf /"` should produce literal
    // output, never execute `rm`.
    const result = await exec('echo', ['hi; rm -rf /tmp/should-not-exist']);
    expect(result.stdout).toContain('hi; rm -rf /tmp/should-not-exist');
  });

  // Compile-time guarantee (documented, not executed):
  //
  //   exec('echo', ['hi'], { shell: true });
  //
  // must be a TypeScript compile error because ExecOptions.shell is typed
  // as `false | undefined`. This cannot be asserted at runtime; it is
  // enforced by `tsc --noEmit` in CI.
});
