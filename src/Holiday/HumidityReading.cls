/// One outdoor station observation. ObservedAt uses fixed-width ISO UTC seconds.
Class Holiday.HumidityReading Extends %Persistent
{

Property Warehouse As %String(MAXLEN = 64) [ Required ];
Property Station As %String(MAXLEN = 16) [ Required ];
Property ObservedAt As %String(MAXLEN = 20) [ Required ];
Property RelativeHumidity As %Double [ Required ];
Property IsHigh As %Boolean [ Required ];
Property IssueUid As %String(MAXLEN = 128);

Index ObservationKey On (Warehouse, Station, ObservedAt) [ Unique ];

}
