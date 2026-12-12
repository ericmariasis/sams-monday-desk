/// One delivery of a weather observation from the native file adapter.
Class Holiday.WeatherFileRow Extends Ens.Request
{
Property Batch As %String(MAXLEN = 32);
Property RowNumber As %Integer;
Property WarehouseId As %String;
Property StationId As %String;
Property ObservedAtUTC As %String;
Property RelativeHumidityPct As %Numeric;
}
