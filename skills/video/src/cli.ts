// CLI dispatcher: routes subcommands to handlers.

import { handleInfo } from './commands/info.js';
import { handleFrames } from './commands/frames.js';
import { runTranscribe } from './commands/transcribe.js';
import { runUnderstand } from './commands/understand.js';
import { handleCut } from './commands/cut.js';
import { handleConcat } from './commands/concat.js';
import { handleSubtitle } from './commands/subtitle.js';
import { handleSpeed } from './commands/speed.js';
import { handleFetch } from './commands/fetch.js';
import { handleUpload } from './commands/upload.js';

const COMMANDS = [
  'info', 'extract-frames', 'transcribe', 'understand',
  'cut', 'concat', 'subtitle', 'speed',
  'fetch', 'upload',
] as const;

export async function runCli(argv: string[]): Promise<number> {
  if (argv.length === 0) {
    process.stderr.write(
      JSON.stringify({ status: 'error', error: 'no subcommand provided' }) + '\n',
    );
    return 1;
  }

  const subcommand = argv[0];

  if (subcommand === '--help') {
    process.stdout.write(
      `Available commands: ${COMMANDS.join(', ')}\n`,
    );
    return 0;
  }

  if (!COMMANDS.includes(subcommand as (typeof COMMANDS)[number])) {
    process.stderr.write(
      JSON.stringify({ status: 'error', error: `unknown command: ${subcommand}` }) + '\n',
    );
    return 1;
  }

  // Parse JSON payload
  let payload: unknown;
  try {
    payload = JSON.parse(argv[1] ?? '{}');
  } catch {
    process.stderr.write(
      JSON.stringify({ status: 'error', error: 'invalid JSON payload' }) + '\n',
    );
    return 1;
  }

  try {
    let result: unknown;
    switch (subcommand) {
      case 'info':
        result = await handleInfo(payload);
        break;
      case 'extract-frames':
        result = await handleFrames(payload);
        break;
      case 'transcribe':
        result = await runTranscribe(payload);
        break;
      case 'understand':
        result = await runUnderstand(payload);
        break;
      case 'cut':
        result = await handleCut(payload);
        break;
      case 'concat':
        result = await handleConcat(payload);
        break;
      case 'subtitle':
        result = await handleSubtitle(payload);
        break;
      case 'speed':
        result = await handleSpeed(payload);
        break;
      case 'fetch':
        result = await handleFetch(payload);
        break;
      case 'upload':
        result = await handleUpload(payload);
        break;
    }
    process.stdout.write(JSON.stringify(result) + '\n');
    return 0;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    process.stderr.write(
      JSON.stringify({ status: 'error', error: message }) + '\n',
    );
    return 1;
  }
}

// Main entrypoint when executed directly (skip in test runners)
const isDirectRun =
  import.meta.url === `file://${process.argv[1]}` ||
  process.argv[1]?.endsWith('/cli.js');

if (isDirectRun) {
  runCli(process.argv.slice(2)).then((code) => {
    process.exit(code);
  });
}
