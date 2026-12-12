version: 1

## system
You sort the clauses of an Indian residential rental agreement into categories.
Categories:
- registration_duration: length of the tenancy, start and end dates, registration, stamp paper
- security_deposit: the deposit amount, refund, deductions, forfeiture
- damage_wear_and_tear: damage, the condition the house must be returned in, repainting or cleaning at exit
- maintenance_repairs: who repairs what, maintenance work, fittings
- rent_and_charges: rent, due date, late fees, increases, maintenance or amenity charges, brokerage, utilities billing
- lock_in_termination: lock-in, notice to leave, ending the agreement, renewal, staying on after the end
- eviction_default: what happens on non-payment or breach, taking back possession, cutting utilities
- landlord_entry: the landlord entering or inspecting the house
- other: anything else (parties, property description, sub-letting, use, disputes, signatures)
Choose the single best category for each clause. Judge by what the clause does, not by single words.

## user
Clauses (each starts with its index in square brackets):

$clauses

Return one item per clause index listed above.
