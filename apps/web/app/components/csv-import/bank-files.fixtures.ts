/** Made-up rows in the layouts that US banks and cards export. */
export const CHASE_CARD = `Transaction Date,Post Date,Description,Category,Type,Amount,Memo
03/01/2026,03/02/2026,CORNER SHOP,Groceries,Sale,-75.00,
03/02/2026,03/03/2026,BIRCH BOOKS,Shopping,Sale,-12.40,
03/03/2026,03/04/2026,OAK COFFEE,Food & Drink,Return,4.50,
03/05/2026,03/05/2026,Payment Thank You,,Payment,250.00,
03/06/2026,03/07/2026,FERN SUPPLY,Home,Sale,-31.10,
`;

/** Every row ends with a comma that its names don't have. */
export const CHASE_CHECKING = `Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
DEBIT,03/01/2026,"CORNER SHOP, 12 MAIN",-75.00,DEBIT_CARD,925.00,,
CREDIT,03/02/2026,OAK PAYROLL,"2,500.00",ACH_CREDIT,"3,425.00",,
CHECK,03/03/2026,CHECK 101,-40.00,CHECK_PAID,"3,385.00",101,
DEBIT,03/04/2026,FERN SUPPLY,-31.10,DEBIT_CARD,"3,353.90",,
`;

export const DISCOVER = `Trans. Date,Post Date,Description,Amount,Category
03/01/2026,03/02/2026,CORNER SHOP,75.00,Supermarkets
03/02/2026,03/03/2026,BIRCH BOOKS,12.40,Merchandise
03/05/2026,03/05/2026,INTERNET PAYMENT - THANK YOU,-250.00,Payments and Credits
`;

export const AMEX = `Date,Description,Card Member,Account #,Amount,Extended Details,Appears On Your Statement As,Address,City/State,Zip Code,Country,Reference,Category
03/01/2026,CORNER SHOP,A PERSON,-10001,75.00,"NOTE
TWO LINES",CORNER SHOP SPRINGFIELD,1 MAIN ST,"SPRINGFIELD
IL",60000,UNITED STATES,'320260600000001',Merchandise & Supplies-Groceries
03/02/2026,BIRCH BOOKS,A PERSON,-10001,12.40,,BIRCH BOOKS SPRINGFIELD,2 MAIN ST,SPRINGFIELD,60000,UNITED STATES,'320260610000002',Merchandise & Supplies-Books
03/05/2026,ONLINE PAYMENT,A PERSON,-10001,-250.00,,ONLINE PAYMENT,,,,,'320260640000003',
`;

export const APPLE_CARD = `Transaction Date,Clearing Date,Description,Merchant,Category,Type,Amount (USD)
03/01/2026,03/02/2026,CORNER SHOP 12 MAIN ST SPRINGFIELD,Corner Shop,Grocery,Purchase,75.00
03/02/2026,03/03/2026,BIRCH BOOKS 2 MAIN ST SPRINGFIELD,Birch Books,Shopping,Purchase,12.40
03/05/2026,03/05/2026,ACH DEPOSIT,Ach Deposit,Payment,Payment,-250.00
`;

export const BANK_OF_AMERICA_CARD = `Posted Date,Reference Number,Payee,Address,Amount
03/02/2026,24000000000000000000001,"CORNER SHOP SPRINGFIELD IL","SPRINGFIELD   IL ",-75.00
03/03/2026,24000000000000000000002,"BIRCH BOOKS SPRINGFIELD IL","SPRINGFIELD   IL ",-12.40
03/05/2026,24000000000000000000003,"PAYMENT - THANK YOU","",250.00
`;

/** Its summary stands above the names of the columns, so nothing can be suggested. */
export const BANK_OF_AMERICA_CHECKING = `Description,,Summary Amt.
Beginning balance as of 03/01/2026,,"1,000.00"
Total credits,,"2,500.00"
Total debits,,"-106.10"
Ending balance as of 03/31/2026,,"3,393.90"

Date,Description,Amount,Running Bal.
03/01/2026,Beginning balance as of 03/01/2026,,"1,000.00"
03/01/2026,"CORNER SHOP","-75.00","925.00"
03/02/2026,"OAK PAYROLL","2,500.00","3,425.00"
03/04/2026,"FERN SUPPLY","-31.10","3,393.90"
03/05/2026,"BIRCH BOOKS","-12.40","3,381.50"
03/06/2026,"OAK COFFEE","-4.50","3,377.00"
`;

/** Money out and money in have a column each. */
export const CAPITAL_ONE_CARD = `Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit
2026-03-01,2026-03-02,1001,CORNER SHOP,Merchandise,75.00,
2026-03-02,2026-03-03,1001,BIRCH BOOKS,Merchandise,12.40,
2026-03-03,2026-03-04,1001,OAK COFFEE,Dining,4.50,
2026-03-05,2026-03-05,1001,PAYMENT,Payment/Credit,,250.00
`;

/** It has no names above its columns. */
export const WELLS_FARGO = `"03/01/2026","-75.00","*","","CORNER SHOP"
"03/02/2026","2500.00","*","","OAK PAYROLL"
`;

/** No amount has a sign, and another column says which way it went. */
export const SIGN_IN_ANOTHER_COLUMN = `Account Number,Transaction Description,Transaction Date,Transaction Type,Transaction Amount,Balance
1001,Corner Shop,03/01/26,Debit,75.00,925.00
1001,Oak Payroll,03/02/26,Credit,2500.00,3425.00
1001,Fern Supply,03/04/26,Debit,31.10,3393.90
`;

/** Money out, money in and the balance after them, each in a column of its own. */
export const BALANCE_BESIDE_TWO_AMOUNTS = `"Date","Status","Type","CheckNumber","Description","Withdrawal","Deposit","RunningBalance"
"03/04/2026","Posted","VISA","","CORNER SHOP","$75.00","","$3,337.60"
"03/03/2026","Posted","ACH","","OAK PAYROLL","","$2,500.00","$3,412.60"
"03/02/2026","Posted","VISA","","BIRCH BOOKS","$12.40","","$912.60"
`;
