"""Structured Data Analysis Tool: bounded CSV and JSON inspection, filtering, sorting, and aggregation."""

import json
from typing import Any, Dict, List, Literal, Optional

import pandas as pd
from pydantic import BaseModel, Field, ValidationError

from app.services.workspace_service import WorkspaceLimitError, WorkspaceService
from app.tools.base import BaseTool, ToolResult


class _DataAnalysisInput(BaseModel):
    operation: Literal[
        "inspect", "summary", "describe", "filter", "sort", "group_aggregate"
    ] = "inspect"
    path: str = Field(..., min_length=1, max_length=255)
    column: Optional[str] = None
    operator: Optional[Literal["eq", "ne", "gt", "lt", "gte", "lte", "contains"]] = None
    value: Optional[Any] = None
    ascending: bool = True
    group_by: Optional[str] = None
    agg_column: Optional[str] = None
    agg_func: Literal["count", "sum", "mean", "min", "max"] = "count"
    limit: int = Field(default=20, ge=1, le=100)


class StructuredDataTool(BaseTool):
    """Performs bounded, eval-free CSV and JSON data analysis inside the user workspace."""

    name = "data_analyzer"
    version = "1.0.0"
    description = (
        "Inspect and analyze CSV or JSON files in the user's workspace: column types, "
        "missing values, descriptive statistics, filtering, sorting, and group aggregation."
    )
    permission = "read"
    is_external = False
    idempotent = True
    supported_operations = [
        "inspect",
        "summary",
        "describe",
        "filter",
        "sort",
        "group_aggregate",
    ]
    input_schema = {
        "type": "object",
        "properties": {
            "operation": {
                "type": "string",
                "enum": ["inspect", "summary", "describe", "filter", "sort", "group_aggregate"],
            },
            "path": {"type": "string"},
            "column": {"type": "string"},
            "operator": {"type": "string", "enum": ["eq", "ne", "gt", "lt", "gte", "lte", "contains"]},
            "value": {},
            "ascending": {"type": "boolean"},
            "group_by": {"type": "string"},
            "agg_column": {"type": "string"},
            "agg_func": {"type": "string", "enum": ["count", "sum", "mean", "min", "max"]},
            "limit": {"type": "integer"},
        },
        "required": ["path"],
    }

    def __init__(
        self,
        workspace_service: WorkspaceService,
        max_file_bytes: int = 5 * 1024 * 1024,
        max_rows: int = 5000,
        max_cols: int = 50,
    ) -> None:
        self._ws = workspace_service
        self._max_file_bytes = max_file_bytes
        self._max_rows = max_rows
        self._max_cols = max_cols

    def _load_dataframe(self, user_id: str, rel_path: str) -> pd.DataFrame:
        fpath = self._ws.resolve_safe_path(user_id, rel_path, must_exist=True)
        if not fpath.is_file():
            raise ValueError("Requested path is not a file.")
        size = fpath.stat().st_size
        if size > self._max_file_bytes:
            raise WorkspaceLimitError(
                f"File size ({size} bytes) exceeds limit ({self._max_file_bytes} bytes)."
            )

        ext = fpath.suffix.lower()
        if ext == ".csv":
            df = pd.read_csv(fpath, nrows=self._max_rows)
        elif ext == ".json":
            with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                raw = json.load(fh)
            if isinstance(raw, list):
                df = pd.DataFrame(raw[: self._max_rows])
            elif isinstance(raw, dict):
                df = pd.DataFrame([raw])
            else:
                raise ValueError("JSON root must be an object or array of objects.")
        else:
            raise ValueError("data_analyzer supports only .csv and .json files.")

        if len(df.columns) > self._max_cols:
            df = df.iloc[:, : self._max_cols]
        return df

    @staticmethod
    def _validate_col(df: pd.DataFrame, col: Optional[str], label: str = "column") -> str:
        if not col or col not in df.columns:
            raise ValueError(f"Invalid {label} '{col}'. Available: {list(df.columns)}")
        return col

    def execute(self, params: Dict[str, Any], user_id: Optional[str] = None) -> ToolResult:
        if not user_id:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error="Authenticated user_id is required for data_analyzer.",
            )
        try:
            req = _DataAnalysisInput(**params)
        except ValidationError as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=f"Invalid data_analyzer input: {exc}",
            )

        try:
            df = self._load_dataframe(user_id, req.path)
            rel_path = self._ws.get_file_metadata(user_id, req.path)["path"]

            if req.operation in ("inspect", "summary"):
                out = {
                    "source": rel_path,
                    "row_count": int(len(df)),
                    "column_count": int(len(df.columns)),
                    "columns": [
                        {
                            "name": str(col),
                            "dtype": str(df[col].dtype),
                            "missing_count": int(df[col].isna().sum()),
                        }
                        for col in df.columns
                    ],
                    "preview": df.head(min(req.limit, 10)).astype(object).fillna("").to_dict(orient="records"),
                }

            elif req.operation == "describe":
                desc = df.describe(include="all").astype(object).fillna("").to_dict()
                out = {
                    "source": rel_path,
                    "row_count": int(len(df)),
                    "statistics": desc,
                }

            elif req.operation == "filter":
                col = self._validate_col(df, req.column)
                if not req.operator:
                    raise ValueError("Filter operation requires 'operator'.")
                series = df[col]
                val = req.value
                if req.operator == "eq":
                    filtered = df[series == val]
                elif req.operator == "ne":
                    filtered = df[series != val]
                elif req.operator == "gt":
                    filtered = df[pd.to_numeric(series, errors="coerce") > float(val)]
                elif req.operator == "lt":
                    filtered = df[pd.to_numeric(series, errors="coerce") < float(val)]
                elif req.operator == "gte":
                    filtered = df[pd.to_numeric(series, errors="coerce") >= float(val)]
                elif req.operator == "lte":
                    filtered = df[pd.to_numeric(series, errors="coerce") <= float(val)]
                else:  # contains
                    filtered = df[series.astype(str).str.contains(str(val), case=False, na=False)]

                out = {
                    "source": rel_path,
                    "matched_rows": int(len(filtered)),
                    "rows": filtered.head(req.limit).astype(object).fillna("").to_dict(orient="records"),
                }

            elif req.operation == "sort":
                col = self._validate_col(df, req.column)
                sorted_df = df.sort_values(by=col, ascending=req.ascending)
                out = {
                    "source": rel_path,
                    "sorted_by": col,
                    "ascending": req.ascending,
                    "rows": sorted_df.head(req.limit).astype(object).fillna("").to_dict(orient="records"),
                }

            else:  # group_aggregate
                grp_col = self._validate_col(df, req.group_by, label="group_by")
                target_col = (
                    self._validate_col(df, req.agg_column, label="agg_column")
                    if req.agg_column
                    else grp_col
                )
                if req.agg_func == "count":
                    agg_df = df.groupby(grp_col)[target_col].count().reset_index(name="count")
                else:
                    numeric_series = pd.to_numeric(df[target_col], errors="coerce")
                    tmp = df.assign(_agg_val=numeric_series)
                    agg_df = (
                        tmp.groupby(grp_col)["_agg_val"]
                        .agg(req.agg_func)
                        .reset_index(name=f"{req.agg_func}_{target_col}")
                    )
                out = {
                    "source": rel_path,
                    "group_by": grp_col,
                    "agg_func": req.agg_func,
                    "groups": agg_df.head(req.limit).fillna(0).to_dict(orient="records"),
                }

            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=True,
                output=out,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=f"Data analysis failed: {exc}",
            )
