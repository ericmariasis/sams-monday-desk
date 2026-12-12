# Warehouse weather source

The contest places CrunchCo Distribution Center (`LOC-WARE-001`) at 40.264070, −76.795410 in Harrisburg, Pennsylvania. The Harrisburg Capital City Airport weather station (`KCXY`, 40.21714, −76.85147) is approximately 7.1 km away by great-circle distance. Outdoor relative humidity at the airport is a signal for a warehouse inspection. Confirm conditions indoors before taking action on product. [Warehouse record](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/locations.csv) · [Station metadata](https://mesonet.agron.iastate.edu/sites/site.php?network=PA_ASOS&station=CXY)

## Replaying November 2026

`KCXY.csv` contains eight selected NOAA/National Weather Service station observations. We copied the reported whole-number percentages from the three-day history on November 30, 2026 and converted the display times from EST to UTC by adding five hours. The selected local times were November 29 at 03:56, 04:56, 05:56, 06:56, 09:56, 22:56 and 23:56, and November 30 at 00:56. There are gaps between the selected reports. The replay ends at 05:56 UTC on November 30 and describes weather at those observation times. It makes no claim about the weather on December 11. [NWS station observation history](https://forecast.weather.gov/data/obhistory/KCXY.html)

To look up the historical observations after the NWS page rolls forward, search Iowa Environmental Mesonet's ASOS archive for Pennsylvania station `CXY`, November 29–30, 2026. Use UTC and include routine METAR reports. Recalculated humidity may differ slightly in rounding from the NWS displayed percent retained here. [IEM historical observation download](https://mesonet.agron.iastate.edu/request/download.phtml)

## Following a file through native SCO Data Integration

The private launcher delivers the recorded station values as a CSV file to `/tmp/holiday-weather/inbox` in its own SCO container. The delivery adds a batch ID, row number, station, and warehouse to the two archived columns. The timestamp and percentage are unchanged. The newest report in this replay is 89%. The preceding 86% observation opened the current inspection.

The installed production follows the file-service, request, DTL mapping and BPL process pattern in the [pinned SCO Workbench generator](https://github.com/intersystems-community/sco-workbench/blob/552b3cc1b62d53aa243974c37907c635479b2d9f/backend/src/integration/integration-generator.ts). These are project-supplied native classes. The runtime does not require an AI provider to generate code.

| Production step | What to inspect |
| --- | --- |
| [Holiday.WeatherFileService](../../src/Holiday/WeatherFileService.cls) | The native `EnsLib.File.InboundAdapter` picks up the completed CSV and sends one typed request per row. |
| [Holiday.WeatherMapping](../../src/Holiday/WeatherMapping.cls) | Source warehouse, station, UTC observation time and outdoor RH map to the four fields of the humidity record. |
| [Holiday.WeatherProcess](../../src/Holiday/WeatherProcess.cls) | The BPL process applies the DTL and the existing warehouse episode rules. A new sustained episode can open a native `SC.Data.Issue`. |
| [Holiday.WeatherImportReceipt](../../src/Holiday/WeatherImportReceipt.cls) | Every delivery has its own audit result. Replaying a station/timestamp with the same value records a duplicate delivery referencing the original issue. |

The launcher checks the receipts against the actual file-service-to-process message headers in IRIS. To inspect the proof directly in namespace `SC`, query the following after launching the warehouse. The first query shows the source deliveries, and the second shows each mapped outcome. Join on batch and row number when examining a particular file.

```sql
SELECT msg.Batch, msg.RowNumber, msg.ObservedAtUTC, msg.RelativeHumidityPct,
       h.SourceConfigName, h.TargetConfigName, h.SessionId
FROM Ens.MessageHeader h JOIN Holiday.WeatherFileRow msg ON h.MessageBodyId=msg.ID
WHERE h.MessageBodyClassName='Holiday.WeatherFileRow'
  AND h.SourceConfigName='Holiday.WeatherFileService' AND h.TargetConfigName='Holiday.WeatherProcess'
ORDER BY h.ID;

SELECT Batch, RowNumber, ObservedAt, RelativeHumidity, Outcome, IssueUid
FROM Holiday.WeatherImportReceipt ORDER BY ID;
```

To rehearse only the import and duplicate check, run `python -B verify_weather_import.py` from the project folder with Docker running. It creates a fresh SCO container with no network or published ports and removes that container afterward. Eight original observations and two duplicates should produce ten production requests, ten delivery receipts, eight distinct readings and two inspection issues. The full project verifier also checks the native KPI, the saved bin decisions and the affected store tickets.

## Fetching a current observation

Run `python -B humidity_weather.py --latest` for one normalized JSON observation. The adapter fetches NOAA's decoded METAR over HTTPS with a 15-second timeout. It uses the UTC observation timestamp and the relative humidity reported in percent. Missing timestamps, missing or out-of-range humidity, the wrong station, and reports over three hours old or over five minutes in the future stop ingestion. Those two freshness limits are application settings for this demo. No API key is required. [NOAA decoded KCXY report](https://tgftp.nws.noaa.gov/data/observations/metar/decoded/KCXY.TXT)
