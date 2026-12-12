/// Per-delivery audit. A duplicate input has a receipt but no additional observation or issue.
Class Holiday.WeatherImportReceipt Extends %Persistent
{
Property Batch As %String(MAXLEN = 32) [ Required ];
Property RowNumber As %Integer [ Required ];
Property ObservedAt As %String(MAXLEN = 20) [ Required ];
Property RelativeHumidity As %Double [ Required ];
Property Outcome As %String(MAXLEN = 20) [ Required ];
Property IssueUid As %String(MAXLEN = 128);
Index Delivery On (Batch, RowNumber) [ Unique ];
}
