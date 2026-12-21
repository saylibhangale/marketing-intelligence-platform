# Optional Power Query import recipe
The simplest method is Home > Get data > Text/CSV for each CSV. In Power Query, rename each table to the basename below and set the types listed.

| Table | Data types |
|---|---|
| CampaignDaily | report_date=Date; campaign_id, campaign_name, channel, region=Text; all remaining columns=Whole Number |
| QualityRuns | all IDs, timestamps, status, snapshot date, gate_reasons, error=Text; threshold=Decimal Number; quarantined_rows, is_published, is_current_quality=Whole Number |
| QualitySources | quality_run_id, source_file=Text; reject_rate=Decimal Number; remaining fields=Whole Number |
| QualityRejections | source_record_number=Whole Number; remaining fields=Text |
| WarehousePublication | all fields=Text |
| WarehouseReconciliation | measure=Text; expected, actual, matched=Whole Number |

For a parameterized source path, create a text parameter named ReportFolder containing the absolute path of data/report, e.g. C:\Users\YourName\Documents\marketing_intelligence_v2\data\report. Create a blank query called CampaignDaily, open Advanced Editor, paste:

```powerquery
let
    Source = Csv.Document(File.Contents(ReportFolder & "\CampaignDaily.csv"),[Delimiter=",",Encoding=65001,QuoteStyle=QuoteStyle.Csv]),
    Header = Table.PromoteHeaders(Source,[PromoteAllScalars=true]),
    Types = Table.TransformColumnTypes(Header, {
        {"report_date", type date},{"campaign_id",type text},{"campaign_name",type text},{"channel",type text},{"region",type text},
        {"leads",Int64.Type},{"mqls",Int64.Type},{"sqls",Int64.Type},{"won_leads",Int64.Type},{"won_deals",Int64.Type},
        {"revenue_cents",Int64.Type},{"impressions",Int64.Type},{"clicks",Int64.Type},{"spend_cents",Int64.Type},{"spend_missing",Int64.Type}
    }, "en-US")
in
    Types
```

Use the same pattern for the other five tables, changing the filename and type list. Do not change the CSV data grain or replace missing spend with zero. Make sure the parameter path matches your laptop. This is an alternative to point-and-click CSV import, not a required additional step.
