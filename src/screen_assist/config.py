"""Config loading. Creates a default config.toml on first run."""
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "screen-assist"
CONFIG_PATH = CONFIG_DIR / "config.toml"

DEFAULT_VAULT_DIR = str(Path.home() / "Obsidian" / "Screen Assist")

DEFAULT_CONFIG = """\
port = 8765
text_cap = 8000
timeout_seconds = 120
# Where 💾 saves append daily notes. Point it at a folder in your Obsidian
# vault; "~" is allowed. The folder's parent must already exist.
vault_save_dir = "~/Obsidian/Screen Assist"

[agents.claude]
command = ["claude", "-p", "--tools", "", "--strict-mcp-config"]
model_flag = "--model"
# models = ["fable", "opus-4.8", "haiku"]
models = []

[agents.codex]
command = ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check"]
image_flag = "-i"
model_flag = "-m"
models = []

"""


@dataclass
class AgentConfig:
    command: list[str]
    image_flag: str | None = None
    model_flag: str | None = None
    models: list[str] = field(default_factory=list)

    @property
    def claude_stdin(self) -> bool:
        return (bool(self.command) and Path(self.command[0]).name == "claude"
                and ("-p" in self.command or "--print" in self.command))

    @property
    def supports_images(self) -> bool:
        return self.claude_stdin or bool(self.image_flag)


@dataclass
class Config:
    port: int
    text_cap: int
    timeout_seconds: int
    vault_save_dir: str
    agents: dict[str, AgentConfig]


def load_config(path: Path = CONFIG_PATH) -> Config:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_CONFIG)
    data = tomllib.loads(path.read_text())
    agents = {
        name: AgentConfig(
            command=list(a["command"]),
            image_flag=a.get("image_flag"),
            model_flag=a.get("model_flag"),
            models=[str(m) for m in a.get("models", [])],
        )
        for name, a in data.get("agents", {}).items()
        if name.casefold() != "hermes"  # Retired, including in existing user configs.
    }
    return Config(
        port=data.get("port", 8765),
        text_cap=data.get("text_cap", 8000),
        timeout_seconds=data.get("timeout_seconds", 120),
        vault_save_dir=str(Path(data.get("vault_save_dir", DEFAULT_VAULT_DIR)).expanduser()),
        agents=agents,
    )
