import csv
import json
import traceback
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from .provenance import sha256
from .validation import assert_accounting

EMPTY_COLUMNS = {
    "review_aggregates_staging": [
        "country",
        "product_type_candidate",
        "rating",
        "review_count",
        "validation_status",
    ],
}
DESCRIPTIONS = {
    "country": "판매시장 ISO2. 제조사 테이블은 소재국 KR이며 별도 의미",
    "reporter_country": "수출입 통계 작성국 KR, 판매대상국과 구별",
    "product_type": "제목·플랫폼 카테고리의 보수적 제품유형 후보",
    "product_type_candidate": "사람 검수 전 제품유형 후보; 확정 유형 아님",
    "statistic_scope": "실제 통계 범위, 기초화장품 전체를 제품별로 복제하지 않음",
    "snapshot_key": "기간 후보 또는 미상 스냅샷 해시, 동일 관측시점 확정 아님",
    "period_candidate": "수집 폴더의 기간 후보, 호출로그로 별도 확인 필요",
    "source_id": "inventory.source_id로 연결하는 파일 출처 식별자",
    "source_row": "원본 CSV 물리 헤더 이후 행/JSON 배열 항목 위치",
    "source_url": "공식 문서/출처 URL; 쿼리 비밀값 제거",
    "collected_at": "실제 수집일; 근거 미확보 시 NULL",
    "source_amount_unit": "원본 금액 단위. CSV는 확정한 천 달러, 공식 API는 달러",
    "source_weight_unit": "원본 중량 단위. CSV는 확정한 톤, 공식 API는 kg",
    "displayed_price": "명시된 상품 표시 가격을 직접 파싱한 값",
    "raw_floor_price": "원본 API 최저 가격 숫자; 배율 변환 전",
    "observed_raw_to_display_ratio": "해당 응답에서 관측한 숫자/표시가 배율",
    "period_gmv_raw": "원본 기간 판매금액 숫자. 통화는 추정, 세금·환불·할인 기준은 미확인",
    "realized_average_price": "GMV 단위 확인 전 NULL; 표시가와 별도 지표",
    "registration_id": "공식 등록번호 후보 ENTP_SEQ, 충돌은 전부 격리",
    "business_number": "사업자번호 문자열; 이름만으로 기업 병합 금지",
    "certification_id": "사업자·명칭·주소 기반 인증 추출행 식별자",
    "current_certification_status": "현재 인증 유효성 미확인 NULL, false로 대체 금지",
    "validation_status": "행/데이터셋별 미검증 제한 상태",
    "value_native": "원본 숫자를 정밀도 보존한 값, 단위 추정 금지",
    "volume_value": "단일 명시적 ml/g 제목 라벨 주장, 미검증/복수 표시는 NULL",
    "volume_unit": "ml 또는 g 등, 밀도 근거 없이 변환 금지",
}

DESCRIPTIONS |= json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "column_descriptions.json").read_text(
        encoding="utf-8"
    )
)
DATE_COLUMNS = {
    "start",
    "end",
    "week_start",
    "launch_date",
    "first_review_date",
    "last_review_date",
    "recorded_on",
}
DATE_COLUMNS |= {"wide_start", "wide_end", "long_start", "long_end"}


def column_spec(column, sample, keys):
    if isinstance(sample, bool) or column in {
        "provisional",
        "manufacturer_confirmed",
        "gmv_unit_verified",
        "cgmp_current_status",
        "current_certification_status",
    }:
        datatype = "boolean"
    elif column.endswith("_count") or column in {"source_row", "source_column", "year"}:
        datatype = "bigint"
    elif isinstance(sample, (Decimal, float)) or column in {
        "scale",
        "volume_value",
        "realized_average_price",
        "unit_cost",
        "moq_native",
        "rating",
    }:
        datatype = "numeric"
    elif isinstance(sample, int):
        datatype = "bigint"
    elif isinstance(sample, (list, dict)):
        datatype = "jsonb"
    elif column in DATE_COLUMNS | {"review_date", "permit_date", "checked_at", "retrieved_at"}:
        datatype = "date"
    elif column == "collected_at":
        datatype = "timestamptz"
    else:
        datatype = "text"
    unit = "N/A"
    if "_pct" in column:
        unit = "%"
    elif column == "last_6m_export_native":
        unit = "row.unit (CSV는 천 달러, API는 달러)"
    elif column.endswith("_amount_native"):
        unit = "row.source_amount_unit (CSV는 천 달러, API는 달러)"
    elif column.endswith("_weight_native"):
        unit = "row.source_weight_unit (CSV는 톤, API는 kg)"
    elif column == "period_gmv_raw":
        unit = "row.gmv_currency_estimate (추정)"
    elif column == "value_native":
        unit = "UNKNOWN; do not convert"
    elif column.startswith("displayed_price") or column in {
        "price",
        "min",
        "q25",
        "median",
        "q75",
        "max",
    }:
        unit = "row.currency"
    elif column.endswith("_count") or column == "period_units_sold":
        unit = "records/items; exact source scope retained"
    elif column.endswith("_bn_usd_candidate"):
        unit = "십억 달러 (미승인 후보)"
    elif column.endswith("_usd"):
        unit = "달러"
    elif column.endswith("_kg"):
        unit = "kg"
    elif column in {"sales", "forecast_sales", "lost_sales"}:
        unit = "개/주 (목업)"
    elif column in {"stock", "on_order", "inbound", "ordered", "initial_stock"}:
        unit = "개 (목업)"
    elif column == "stock_days":
        unit = "일 (목업)"
    return {
        "column": column,
        "type": datatype,
        "required": column in keys,
        "nullable": column not in keys,
        "description": DESCRIPTIONS.get(column, column),
        "null_rule": "unknown stays NULL; never fill 0",
        "unit": unit,
    }


def json_write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


class Run:
    def __init__(self, output: Path, roots: list[Path]):
        if output.exists():
            raise FileExistsError("Use a new run_id: output must not already exist")
        for root in roots:
            if output.resolve().is_relative_to(root.resolve()):
                raise ValueError("Output cannot be inside an input root")
        if any((parent / ".git").exists() for parent in [output, *output.parents]):
            raise ValueError("Real data output must be outside Git repositories")
        output.mkdir(parents=True)
        self.output = output
        self.roots = roots
        self.started = datetime.now(UTC).isoformat()
        self.inventory = []
        self.tables = {}
        self.statuses = {}
        self.accounting = {}
        self.evidence = {}
        self.quarantine = []
        self.failures = []
        self.extension_files = set()

    def table(
        self,
        name: str,
        rows: list[dict],
        *,
        keys=(),
        status="WARNING",
        notes="",
        storage="datasets",
    ):
        if storage not in {"datasets", "mock_datasets"}:
            raise ValueError("Unsupported public storage location")
        columns = list(dict.fromkeys(k for row in rows for k in row))
        if not columns:
            columns = EMPTY_COLUMNS.get(name, list(keys))
        destination = self.output / storage / (name + ".jsonl")
        destination.parent.mkdir(exist_ok=True)
        with destination.open("w", encoding="utf-8", newline="\n") as handle:
            for row in sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, default=str)):
                handle.write(
                    json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n"
                )
        schema = []
        for column in columns:
            values = [r.get(column) for r in rows if r.get(column) is not None]
            sample = values[0] if values else None
            schema.append(column_spec(column, sample, keys))
        self.tables[name] = {
            "candidate_table": name,
            "rows": len(rows),
            "columns": schema,
            "primary_key_candidate": list(keys),
            "unique": [list(keys)] if keys else [],
            "foreign_key_candidates": {"source_id": "inventory.source_id"}
            if "source_id" in columns
            else {},
            "sha256": sha256(destination),
            "status": status,
            "notes": notes,
            "example": rows[0] if rows else None,
            "schema_status": "DRAFT; not a migration or approved ERD",
        }
        if storage != "datasets":
            self.tables[name]["relative_file"] = destination.relative_to(self.output).as_posix()

    def reject(self, dataset, source, row_number, reason):
        # Deliberately never serialize the input row, text, IDs, or exception values.
        self.quarantine.append(
            {"dataset": dataset, "source_id": source, "row_number": row_number, "reason": reason}
        )

    def finish_dataset(self, name, stats, status, details):
        assert_accounting(stats)
        self.accounting[name] = stats
        self.statuses[name] = {"status": status, "details": details}

    def stopped(self, name, exc):
        """Record where a processor stopped. Messages may contain data, so they are left out."""
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        where = f"{Path(frame.filename).name}:{frame.lineno}"
        self.statuses[name] = {"status": "BLOCKED", "reason": type(exc).__name__, "where": where}
        self.failures.append(name)

    def finish(self):
        json_write(self.output / "schema_draft.json", self.tables)
        json_write(self.output / "quarantine.json", self.quarantine)
        json_write(self.output / "evidence.json", self.evidence)
        json_write(self.output / "accounting.json", self.accounting)
        json_write(self.output / "status.json", self.statuses)
        manifest = {
            "processed_at": self.started,
            "roots": [str(p) for p in self.roots],
            "tables": self.tables,
            "statuses": self.statuses,
            "source_file_count": len(self.inventory),
            "data_version": self.evidence.get("data_version"),
        }
        json_write(self.output / "manifest.json", manifest)
        with (self.output / "accounting.csv").open("w", encoding="utf-8-sig", newline="") as f:
            fields = ["dataset", "input", "duplicates", "excluded", "review", "clean", "aggregate"]
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for dataset, counts in self.accounting.items():
                writer.writerow({"dataset": dataset, **counts})


def counts():
    return dict.fromkeys(["input", "duplicates", "excluded", "review", "clean", "aggregate"], 0)
