"""Write episodes/a4_final_episodes.yaml: the 30 episodes of the final evaluation (P8)."""
from __future__ import annotations

from ..final_set import write_final_episodes


def main(argv: list[str] | None = None) -> None:
    path = write_final_episodes()
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
