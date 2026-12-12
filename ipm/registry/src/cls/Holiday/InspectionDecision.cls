/// The current indoor inspection finding for one lot on one native SCO humidity issue.
Class Holiday.InspectionDecision Extends %Persistent
{

Property issueUid As %String(MAXLEN = 36) [ Required ];
Property lotId As %String(MAXLEN = 64) [ Required ];
Property decision As %String(VALUELIST = ",can_ship,hold", MAXLEN = 8) [ Required ];

/// Null on ordinary holds and on the precautionary full-lot hold.
Property countedHoldUnits As %Integer(MINVAL = 1);
Property activeCrewReport As %String(VALUELIST = ",precaution,counted", MAXLEN = 16);
/// A missing revision on a pre-existing decision is read as revision 1.
Property decisionRevision As %Integer(MINVAL = 1);
/// A pre-revision blanket clearance could not be reconciled with the crew count and current stock.
Property reviewRequired As %Boolean;

Index IssueLot On (issueUid, lotId) [ Unique ];
Index LotDecision On (lotId, decision);

}
