import type { Reporter } from '@playwright/test/reporter';
import { runWorkspaceCommand } from './db';

export default class WorkspaceCleanup implements Reporter {
  onEnd(): { status: 'failed' } | undefined {
    // onEnd runs after the web server plugin has released Windows Chroma file handles.
    try {
      runWorkspaceCommand('cleanup');
    } catch {
      console.error('Playwright workspace cleanup failed for this isolated run.');
      return { status: 'failed' };
    }
  }
}
