declare module 'node:child_process' {
  export function execSync(command: string, options?: { encoding?: string; [key: string]: unknown }): string;
}

declare module 'child_process' {
  export function execSync(command: string, options?: { encoding?: string; [key: string]: unknown }): string;
}
