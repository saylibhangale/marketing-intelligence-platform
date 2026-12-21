# Build the native Power BI Desktop report (Windows)

This pack contains the fully functional standalone HTML companion, six prepared CSV files, DAX formulas, a theme and precise report layout. It does not contain a .pbix or .pbip file: Power BI Desktop is not installed in the build environment, so the native report must be assembled and tested on your laptop. The HTML version is not a Power BI report. The data and business calculations have been tested independently.

## 1. Load data
Run `python run_phase7.py` first. Open Power BI Desktop → Blank report. Use Home → Get data → Text/CSV and load the six files in data/report. Rename the queries to CampaignDaily, QualityRuns, QualitySources, QualityRejections, WarehousePublication, and WarehouseReconciliation. In Transform Data, apply the types in Power_Query_Import.md. Close & Apply.

## 2. Create relationships
In Model view connect QualityRuns[quality_run_id] (1) to QualitySources[quality_run_id] (*) and QualityRejections[quality_run_id] (*), active single direction. Remove autodetected relationships between QualitySources and QualityRejections, between warehouse publication and audit data, or between quality data and CampaignDaily. Keep WarehousePublication and WarehouseReconciliation disconnected; those each describe the exported warehouse snapshot, not whichever quality attempt is selected. Marketing page filters apply only to CampaignDaily.

## 3. Measures and formatting
Use Modeling → New measure and enter each line from measures.dax individually. Create the Run Label calculated column on QualityRuns using New column. Set currency formats for the USD measures, percentage formats for rates and ROI, 2 decimal places for ROAS. Set counts to whole numbers. Date slicer should use report_date directly instead of Date Hierarchy. QualityRuns timestamps are stored as UTC text. Place Run Label in a single-select slicer on the quality page.

## 4. Theme
View → Themes → Browse for themes → select Marketing_Intelligence_Theme.json. Use a light canvas, navy headings, teal accent, minimal gridlines and aligned cards. Set each page to 16:9.

## Page 1 — Executive overview
| Visual | Field / measures |
|---|---|
| Cards (4) | Won Revenue USD, Marketing Spend USD, Campaign ROI Proxy, Total Leads |
| Line chart | X: CampaignDaily[report_date]; Y: Won Revenue USD |
| Clustered bar | Axis: channel; value: Won Revenue USD |
| Campaign table | campaign_name, channel, Total Leads, Won Revenue USD, Marketing Spend USD, Campaign ROI Proxy, Campaign Revenue Rank |
| Slicers | report_date (between), channel, region, campaign_name |

Sort the campaign table by Won Revenue USD descending.

## Page 2 — Marketing analytics
| Visual | Field / measures |
|---|---|
| Cards | Lead to MQL Rate, MQL to SQL Rate, Lead to Win Rate, Cost per Lead USD |
| Funnel | Values in order: Total Leads, MQLs, SQLs, Won Leads (or create four aligned cards/bars if Desktop funnel does not accept multiple measures) |
| Bar | Axis: channel; value: MQL to SQL Rate |
| Matrix | Rows: channel; values: Total Leads, MQLs, SQLs, Won Leads, Won Deals, Cost per Lead USD, ROAS |
| Slicers | report_date, channel, region, campaign_name |

## Page 3 — Data quality monitoring
| Visual | Field / measures |
|---|---|
| Single-select slicer | QualityRuns[Run Label] |
| Cards | Selected Run Status, Raw Records, Accepted Records, Quarantined Records, Published Records, Rejection Rate |
| Source matrix | QualitySources[source_file], raw, accepted, quarantined, reject_rate, published_rows, count_reconciled; use SUM for counts and MAX for rate within a selected run/source |
| Rejection table | QualityRejections[source_file], source_record_number, rule_codes, reasons (select Don't summarize for row number) |
| Warehouse reconciliation table | WarehouseReconciliation[measure], expected, actual, matched; select Don't summarize; always describes current exported warehouse |
| Published reference | WarehousePublication[snapshot_date] and quality_run_id |

Default the slicer to the PASS run whose is_published=1. Test it with the BLOCKED run; zero rows should publish while the separate warehouse reconciliation remains unchanged. Avoid aggregating rejected rows across runs. Apply conditional colors to blocked/failed statuses and unmatched counts.

## 5. Validate before saving
Unfiltered marketing totals: 17,097 leads, 10,267 MQLs, 5,510 SQLs, 1,358 won leads, 1,449 won deals, $152,196.46 spend, $4,928,499.00 booked won revenue. Dirty PASS audit: 22,615 raw, 22,604 accepted, 11 quarantined. Severe BLOCKED audit: lead rejection rate 9.12%, zero published records. If you rerun the pipeline, run IDs and audit history may differ.
Save as Marketing_Intelligence.pbix in your portfolio folder. Click Refresh after re-running the export. This is a Desktop report, not a Power BI Service refresh schedule (Phase 8/9). 

Microsoft documentation: https://learn.microsoft.com/power-query/connectors/textcsv ; https://learn.microsoft.com/power-bi/transform-model/desktop-create-and-manage-relationships
