"""Print the Mermaid ER diagram of the six main tables from the SQLAlchemy models.

Usage: python -m scripts.er_diagram   (pasted into docs/architecture.md)
"""

from app.db.base import Base

TABLES = (
    "users",
    "saved_stocks",
    "research_tasks",
    "agent_results",
    "source_documents",
    "research_reports",
)


def build() -> str:
    lines = ["erDiagram"]
    for name in TABLES:
        for column in Base.metadata.tables[name].columns:
            for fk in column.foreign_keys:
                parent = fk.column.table.name
                if parent in TABLES:
                    lines.append(f"    {parent} ||--o{{ {name} : {column.name}")
    for name in TABLES:
        lines.append(f"    {name} {{")
        for c in Base.metadata.tables[name].columns:
            kind = str(c.type).split("(")[0].replace(" ", "_").lower()
            key = " PK" if c.primary_key else " FK" if c.foreign_keys else ""
            lines.append(f"        {kind} {c.name}{key}")
        lines.append("    }")
    return "\n".join(lines)


if __name__ == "__main__":
    import app.models  # noqa: F401  registers every table

    print(build())
