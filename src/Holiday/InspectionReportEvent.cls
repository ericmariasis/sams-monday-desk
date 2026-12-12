/// Immutable copy of the sample crew evidence and units Sam held against a native SCO issue.
Class Holiday.InspectionReportEvent Extends %Persistent
{

Property issueUid As %String(MAXLEN = 36) [ Required ];
Property lotId As %String(MAXLEN = 64) [ Required ];
Property reportId As %String(MAXLEN = 16) [ Required ];
Property heldUnits As %Integer(MINVAL = 1) [ Required ];
Property recordedAt As %String(MAXLEN = 40) [ Required ];
Property reportJson As %String(MAXLEN = 8000) [ Required ];

Index IssueHistory On (issueUid, lotId);

}
