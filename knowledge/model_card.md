# Churn model card

## What the model uses
The churn model (Part 1 of the project) uses five fields: tenure_months, monthly_charges,
support_calls, contract and internet_service. It does not use names, phone numbers or any personal data.
بالعربية: يستخدم النموذج خمسة حقول فقط ولا يستخدم أي بيانات شخصية مثل الاسم أو رقم الهاتف.

## How good it is
The current champion is a histogram gradient boosting model with an F1 score of 0.59 and a ROC AUC
of 0.77 on the held-out test set. It is promoted only if it beats the previous champion by the gate rules.
بالعربية: دقة النموذج: F1 يساوي 0.59 و ROC AUC يساوي 0.77.

## Main churn drivers
Short tenure, month-to-month contracts, fiber internet with high monthly charges, and many support
calls raise the churn probability. Long two-year contracts lower it.
بالعربية: أسباب المغادرة: مدة اشتراك قصيرة، عقد شهري، فايبر بسعر مرتفع، وكثرة مكالمات الدعم.
