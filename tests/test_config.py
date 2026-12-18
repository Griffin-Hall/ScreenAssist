from pathlib import Path
from screen_assist.config import load_config


def test_creates_default_config_when_missing(tmp_path: Path):
    path = tmp_path / "config.toml"
    cfg = load_config(path)
    assert path.exists()
    assert cfg.port == 8765
    assert cfg.text_cap == 8000
    assert cfg.timeout_seconds == 120
    assert set(cfg.agents) == {"claude", "codex"}
    assert cfg.agents["claude"].command[0] == "claude"
    assert cfg.agents["codex"].image_flag == "-i"
    assert cfg.agents["claude"].image_flag is None
    assert all(a.supports_images for a in cfg.agents.values())


def test_loads_existing_config(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text(
        'port = 9999\ntext_cap = 4000\ntimeout_seconds = 60\n'
        '[agents.claude]\ncommand = ["echo"]\n'
    )
    cfg = load_config(path)
    assert cfg.port == 9999
    assert cfg.agents["claude"].command == ["echo"]
    assert not cfg.agents["claude"].supports_images


def test_existing_config_upgrades_claude_and_ignores_hermes(tmp_path):
    path = tmp_path / "config.toml"
    original = ('[agents.claude]\ncommand = ["claude", "-p"]\nmodels = ["sonnet"]\n'
                '[agents.hermes]\ncommand = ["hermes"]\n')
    path.write_text(original)
    cfg = load_config(path)
    assert set(cfg.agents) == {"claude"}
    assert cfg.agents["claude"].supports_images
    assert cfg.agents["claude"].models == ["sonnet"]
    assert path.read_text() == original


def test_agent_model_fields_parsed(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(
        'port = 8765\n'
        '[agents.claude]\n'
        'command = ["claude", "-p"]\n'
        'model_flag = "--model"\n'
        'models = ["fable", "opus-4.8", "haiku"]\n'
    )
    cfg = load_config(p)
    assert cfg.agents["claude"].model_flag == "--model"
    assert cfg.agents["claude"].models == ["fable", "opus-4.8", "haiku"]


def test_agent_model_fields_default_empty(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[agents.codex]\ncommand = ["codex", "exec"]\n')
    cfg = load_config(p)
    assert cfg.agents["codex"].model_flag is None
    assert cfg.agents["codex"].models == []


def test_default_config_declares_model_flags(tmp_path):
    cfg = load_config(tmp_path / "config.toml")  # first run writes defaults
    assert cfg.agents["claude"].model_flag == "--model"
    assert cfg.agents["codex"].model_flag == "-m"


def test_vault_save_dir_parsed(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('vault_save_dir = "/somewhere/notes"\n'
                 '[agents.claude]\ncommand = ["claude"]\n')
    assert load_config(p).vault_save_dir == "/somewhere/notes"


def test_vault_save_dir_default(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[agents.claude]\ncommand = ["claude"]\n')
    from screen_assist.config import DEFAULT_VAULT_DIR
    assert load_config(p).vault_save_dir == DEFAULT_VAULT_DIR
    assert DEFAULT_VAULT_DIR == str(Path.home() / "Obsidian" / "Screen Assist")


def test_vault_save_dir_expands_home(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('vault_save_dir = "~/Notes/SA"\n[agents.claude]\ncommand = ["claude"]\n')
    assert load_config(p).vault_save_dir == str(Path.home() / "Notes" / "SA")
