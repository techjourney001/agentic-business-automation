# Discovery brief

What the application is for, who it is for and how a pilot would show that it works.
The company in this brief is fictional. The problems come from my experience of large e-commerce companies.

## People

| Person | Needs | What the application does |
|---|---|---|
| Payments clerk | Less typing, and less time finding out why an invoice does not fit | Reads the invoice, checks it, finds the cause and drafts the email |
| Approver | To see quickly what will happen and where each value comes from | One decision, next to the original document with the values marked |
| Customer service | Correct answers to common questions | Drafts a reply from the policy, or passes the message to a person |
| Finance lead | No invoice paid twice, and no payment to a fraudster | One payment for each invoice, only to the account in the records |
| Audit | To see who did what and when | An audit log that shows if a line was edited |

## Scope

| In | Out, and why |
|---|---|
| Invoices, supplier requests and customer messages as text | PDF files and scans: they need text recognition first |
| Invoices in pounds with one purchase order | Other currencies and several orders: a person handles them |
| Proposals, and an outbox of approved actions | Payments and emails themselves: connectors to real systems belong to the customer's project |
| Finding the cause of a stopped invoice | Solving it: a person decides |

## Questions for the first week with a customer

1. How many invoices arrive each month, and how many are stopped? For which reasons?
2. Were invoices paid twice, or to a wrong account, in the last year?
3. How are changed bank details confirmed today?
4. Who may prepare and who may approve, and up to which amount?
5. Which systems hold orders, payments and suppliers, and may an application read them directly?
6. May the text of a document leave the company's own cloud?

## How a pilot is judged

Agree the targets with the customer before the pilot. Nothing below has been measured with real users yet.

| Measure | How |
|---|---|
| Time for each invoice | The same clerks, with and without the application, on similar invoices |
| Values that a clerk corrects | Compared with the original document |
| Stopped invoices with the right cause | The clerk marks each explanation as right or wrong |
| Good invoices that were stopped | Reviewed each week, to adjust the rules |
| Cost for each document | Recorded for every call |

**Stop the pilot** if a wrong amount or a wrong account is proposed for payment.
