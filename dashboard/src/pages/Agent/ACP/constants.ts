import opencodeIcon from "../../../assets/acp/opencode.svg";
import codebuddyIcon from "../../../assets/acp/codebuddy.png";
import anthropicIcon from "../../../assets/providers/anthropic.png";
import openaiIcon from "../../../assets/providers/openai.png";
import moonshotIcon from "../../../assets/acp/moonshot.png";
import cursorIcon from "../../../assets/acp/cursor.png";
import piIcon from "../../../assets/acp/pi.png";
import qwenIcon from "../../../assets/acp/qwen.svg";
import antigravityIcon from "../../../assets/acp/antigravity.svg";
import geminiCliIcon from "../../../assets/acp/gemini-cli.svg";
import copilotIcon from "../../../assets/acp/github-copilot.svg";
import grokIcon from "../../../assets/acp/grok.svg";
import qoderIcon from "../../../assets/acp/qoder.svg";
import kiloIcon from "../../../assets/acp/kilo-code.svg";
import clineIcon from "../../../assets/acp/cline.svg";
import gooseIcon from "../../../assets/acp/goose.svg";
import devinIcon from "../../../assets/acp/devin.svg";
import kiroIcon from "../../../assets/acp/kiro.svg";
import vibeIcon from "../../../assets/acp/mistral-vibe.svg";
import deepseekIcon from "../../../assets/providers/deepseek.png";
import customRunnerIcon from "../../../assets/providers/custom-provider.svg";

/** Built-in ACP runner ids (order preserved in the grid). */
export const BUILTIN_RUNNER_ORDER = [
  "opencode",
  "codebuddy",
  "claude_code",
  "codex",
  "kimi_code",
  "cursor_cli",
  "pi",
  "qwen_code",
  "antigravity",
  "gemini_cli",
  "github_copilot",
  "grok",
  "qoder",
  "kilo_code",
  "cline",
  "factory_droid",
  "auggie",
  "goose",
  "devin",
  "kiro",
  "mistral_vibe",
  "deepseek_harness",
] as const;

export type BuiltinRunnerKey = (typeof BUILTIN_RUNNER_ORDER)[number];

export function isBuiltinRunner(key: string): key is BuiltinRunnerKey {
  return (BUILTIN_RUNNER_ORDER as readonly string[]).includes(key);
}

export const RUNNER_ICONS: Record<string, string> = {
  opencode: opencodeIcon,
  codebuddy: codebuddyIcon,
  claude_code: anthropicIcon,
  codex: openaiIcon,
  kimi_code: moonshotIcon,
  cursor_cli: cursorIcon,
  pi: piIcon,
  qwen_code: qwenIcon,
  antigravity: antigravityIcon,
  gemini_cli: geminiCliIcon,
  github_copilot: copilotIcon,
  grok: grokIcon,
  qoder: qoderIcon,
  kilo_code: kiloIcon,
  cline: clineIcon,
  goose: gooseIcon,
  devin: devinIcon,
  kiro: kiroIcon,
  mistral_vibe: vibeIcon,
  deepseek_harness: deepseekIcon,
};

export const RUNNER_LABEL_KEYS: Record<string, string> = {
  opencode: "acp.runner_opencode",
  codebuddy: "acp.runner_codebuddy",
  claude_code: "acp.runner_claude_code",
  codex: "acp.runner_codex",
  kimi_code: "acp.runner_kimi_code",
  cursor_cli: "acp.runner_cursor_cli",
  pi: "acp.runner_pi",
  qwen_code: "acp.runner_qwen_code",
  antigravity: "acp.runner_antigravity",
  gemini_cli: "acp.runner_gemini_cli",
  github_copilot: "acp.runner_github_copilot",
  grok: "acp.runner_grok",
  qoder: "acp.runner_qoder",
  kilo_code: "acp.runner_kilo_code",
  cline: "acp.runner_cline",
  factory_droid: "acp.runner_factory_droid",
  auggie: "acp.runner_auggie",
  goose: "acp.runner_goose",
  devin: "acp.runner_devin",
  kiro: "acp.runner_kiro",
  mistral_vibe: "acp.runner_mistral_vibe",
  deepseek_harness: "acp.runner_deepseek_harness",
};

export const RUNNER_INTRO_KEYS: Record<string, string> = {
  opencode: "acp.intro_opencode",
  codebuddy: "acp.intro_codebuddy",
  claude_code: "acp.intro_claude_code",
  codex: "acp.intro_codex",
  kimi_code: "acp.intro_kimi_code",
  cursor_cli: "acp.intro_cursor_cli",
  pi: "acp.intro_pi",
  qwen_code: "acp.intro_qwen_code",
  antigravity: "acp.intro_antigravity",
  gemini_cli: "acp.intro_gemini_cli",
  github_copilot: "acp.intro_github_copilot",
  grok: "acp.intro_grok",
  qoder: "acp.intro_qoder",
  kilo_code: "acp.intro_kilo_code",
  cline: "acp.intro_cline",
  factory_droid: "acp.intro_factory_droid",
  auggie: "acp.intro_auggie",
  goose: "acp.intro_goose",
  devin: "acp.intro_devin",
  kiro: "acp.intro_kiro",
  mistral_vibe: "acp.intro_mistral_vibe",
  deepseek_harness: "acp.intro_deepseek_harness",
};

/** Near-black marks on transparent. They need inverting on dark cards. */
const DARK_MARKS = new Set([
  "pi",
  "github_copilot",
  "grok",
  "kilo_code",
  "cline",
  "goose",
]);

export function runnerIconIsDark(key: string): boolean {
  return DARK_MARKS.has(key);
}

export function runnerIcon(key: string): string {
  return RUNNER_ICONS[key] ?? customRunnerIcon;
}

export function runnerLabelKey(key: string): string {
  return RUNNER_LABEL_KEYS[key] ?? "acp.runner_custom";
}

export function runnerIntroKey(key: string): string {
  return RUNNER_INTRO_KEYS[key] ?? "acp.intro_custom";
}

/** One-line install for the host that runs `octop`. Same text in every locale. */
export const RUNNER_INSTALL_COMMANDS: Partial<
  Record<BuiltinRunnerKey, string>
> = {
  opencode: "curl -fsSL https://opencode.ai/v2/install | bash",
  codebuddy: "curl -fsSL https://www.codebuddy.cn/cli/install.sh | bash",
  claude_code: "curl -fsSL https://claude.ai/install.sh | bash",
  codex: "curl -fsSL https://chatgpt.com/codex/install.sh | sh",
  kimi_code: "curl -fsSL https://code.kimi.com/kimi-code/install.sh | bash",
  cursor_cli: "curl https://cursor.com/install -fsS | bash",
  pi: "curl -fsSL https://pi.dev/install.sh | sh",
  qwen_code: "npm install -g @qwen-code/qwen-code@latest",
  antigravity: "curl -fsSL https://antigravity.google/cli/install.sh | bash",
  gemini_cli: "npm install -g @google/gemini-cli",
  github_copilot: "npm install -g @github/copilot",
  grok: "npm install -g @xai-official/grok",
  qoder: "npm install -g @qoder-ai/qodercli",
  kilo_code: "npm install -g @kilocode/cli",
  cline: "npm install -g cline",
  factory_droid: "npm install -g droid",
  auggie: "npm install -g @augmentcode/auggie",
  goose:
    "curl -fsSL https://github.com/aaif-goose/goose/releases/download/stable/download_cli.sh | CONFIGURE=false bash",
  devin: "curl -fsSL https://cli.devin.ai/install.sh | bash",
  kiro: "curl -fsSL https://cli.kiro.dev/install | bash",
  mistral_vibe: "curl -LsSf https://mistral.ai/vibe/install.sh | bash",
  deepseek_harness: "npm install -g @deepseek-ai/dsh@latest",
};

export function runnerInstallCommand(key: string): string | null {
  if (!isBuiltinRunner(key)) return null;
  return RUNNER_INSTALL_COMMANDS[key] ?? null;
}
