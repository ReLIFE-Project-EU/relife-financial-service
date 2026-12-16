# ReLIFE Financial Service

This service estimates the financial returns and risks of building renovation investments. Project partners can compare financing options using expected energy savings, renovation costs, and the investment period, and estimate property value after renovation.

## What it provides

- `POST /risk-assessment` compares financing schemes, including own funds, loans, energy service contracts, and crowdfunding. Monte Carlo simulations return net present value, internal rate of return, return on investment, and simple or discounted payback periods, with uncertainty statistics.
- Investment and annual maintenance costs can be supplied directly or calculated from country-specific reference data and the selected renovation works.
- `POST /arv` estimates after-renovation value and, when baseline energy consumption is supplied, the change in property value. The model was trained on Greek property data. Valuations for other countries also use this Greek-market model.

Output detail ranges from homeowner summaries to distributions for professional analysis.

See the [risk-assessment API reference](docs/API_ARCHITECTURE.md#api-1--risk-assessment-post-risk-assessment) and [property-valuation guide](docs/ARV_API_FRONTEND_CHANGELOG.md) for inputs and outputs.

## Run locally

Requires Python 3.11 and `uv`. From the repository root:

```bash
uv sync --frozen
uv run --frozen run-service
```

Open [API documentation](http://localhost:9090/docs); `GET /health` checks availability. Set `API_HOST` and `API_PORT` to override `0.0.0.0:9090`.

Calculation requests require `SUPABASE_URL`, `SUPABASE_KEY`, `KEYCLOAK_CLIENT_ID`, and `KEYCLOAK_CLIENT_SECRET` in the environment, even without an authentication token. Keep credentials server-side. See [configuration](src/relife_financial/config/settings.py) for authentication defaults.

Run tests with `uv run --frozen pytest`.

## Updating CAPEX/OPEX reference costs

Each country has a single file in [data/countries](src/relife_financial/data/countries/) that contains both its CAPEX and OPEX data. The filename is the country’s uppercase ISO 3166-1 alpha-2 code, such as [ES.json](src/relife_financial/data/countries/ES.json) for Spain.

> [!IMPORTANT]
> Set `country` once at the top of the file. [enums.py](src/relife_financial/data/enums.py) pairs each full country name with its code and lists the supported actions and units.

- **Investment costs** go in `capex`, with one entry per action and material variant. Include the source and any available technical details, and keep the full precision of the quoted price.
- **Equipment prices** can be fixed (EUR) or capacity-based (EUR/kW). When the source gives both a price and a power rating, set `unit_price` to `listed_price_eur / power_kw`.
- **Missing prices** for area measures use `"unit_price": null`. If an action has no record at all, put its name in `absent`, as in [HR.json](src/relife_financial/data/countries/HR.json). If every action has a record, set `absent` to `[]`.
- **Annual maintenance costs** go in `annual_cost_eur` for all four equipment actions. Each charge applies once per measure, regardless of capacity.

> [!TIP]
> Run `uv run --frozen pytest tests/test_cost_datasets.py` to check your edits. A missing or invalid country file prevents the API from starting.

The initial prices came from [ReLIFE_CAPEX.xlsx](archive/capex-opex/ReLIFE_CAPEX.xlsx) and [ReLIFE_OPEX.xlsx](archive/capex-opex/ReLIFE_OPEX.xlsx). The API reads costs only from the country files.

Licensed under [EUPL-1.2](LICENSE).
