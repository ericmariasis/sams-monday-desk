/// Maps the outdoor station feed onto the warehouse humidity record.
Class Holiday.WeatherMapping Extends Ens.DataTransformDTL
{
Parameter REPORTERRORS = 1;
XData DTL [ XMLNamespace = "http://www.intersystems.com/dtl" ]
{
<transform sourceClass='Holiday.WeatherFileRow' targetClass='Holiday.HumidityReading' create='existing' language='objectscript'>
  <assign value='source.WarehouseId' property='target.Warehouse' action='set'/>
  <assign value='source.StationId' property='target.Station' action='set'/>
  <assign value='source.ObservedAtUTC' property='target.ObservedAt' action='set'/>
  <assign value='source.RelativeHumidityPct' property='target.RelativeHumidity' action='set'/>
</transform>
}
}
