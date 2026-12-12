/// Historical B02 edit. Appended in the same transaction as the crew evidence and stock decision.
Class Holiday.InspectionChange Extends %Persistent
{
Property issueUid As %String(MAXLEN = 36) [ Required ];
Property lotId As %String(MAXLEN = 64) [ Required ];
Property reportEventId As %Integer [ Required ];
Property deskLabel As %String(MAXLEN = 32) [ Required ];
Property changesJson As %String(MAXLEN = 16000) [ Required ];
Index OneEditPerEvent On (issueUid, lotId, reportEventId) [ Unique ];
}
