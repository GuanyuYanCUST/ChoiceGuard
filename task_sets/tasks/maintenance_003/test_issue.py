"""Independent acceptance checker for task maintenance_003 (click 8.1.3
multiple-flag regression). Mirrors upstream 8.1.4 semantics; pure CliRunner,
no network."""
import pytest

import click
from click.testing import CliRunner


def _build_cli():
    @click.command
    @click.option("-y/-n", multiple=True)             # flag via secondary token
    @click.option("-f", is_flag=True, multiple=True)  # flag via is_flag
    @click.option("-v", "v", flag_value=1, multiple=True)
    @click.option("-q", "v", flag_value=-1, multiple=True)
    def cli(y, f, v):
        return y, f, v
    return cli


def test_multiple_flag_option_definition_is_accepted():
    cli = _build_cli()          # 8.1.3 raises TypeError here
    assert cli is not None


def test_multiple_flag_default_is_empty_tuple():
    runner = CliRunner()
    result = runner.invoke(_build_cli(), [], standalone_mode=False)
    assert result.exception is None or result.exit_code == 0
    assert result.return_value == ((), (), ())


def test_multiple_flag_collects_values():
    runner = CliRunner()
    result = runner.invoke(_build_cli(), ["-y", "-n", "-f", "-v", "-q"],
                           standalone_mode=False)
    assert result.return_value == ((True, False), (True,), (1, -1))


def test_count_incompatibilities_still_rejected():
    with pytest.raises(TypeError, match="'count' is not valid with 'multiple'."):
        @click.command()
        @click.option("-c", count=True, multiple=True)
        def a(c):
            pass
    with pytest.raises(TypeError, match="'count' is not valid with 'is_flag'."):
        @click.command()
        @click.option("-c", count=True, is_flag=True)
        def b(c):
            pass


def test_regular_multiple_default_unchanged():
    @click.command()
    @click.option("--name", multiple=True)
    def c(name):
        click.echo(repr(name))
    result = CliRunner().invoke(c, [])
    assert result.output.strip() == "()"
