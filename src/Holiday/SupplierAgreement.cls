/// Immutable supplier terms and the receiving ledger baseline at the time of agreement.
Class Holiday.SupplierAgreement Extends %Persistent
{

Property agreementKey As %String(MAXLEN = 36) [ Required ];
Property agreementJson As %String(MAXLEN = 3641144) [ Required ];

Index AgreementKeyIndex On agreementKey [ Unique ];

}
