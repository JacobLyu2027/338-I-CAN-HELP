Satyrn Operations
Aggregation/Superlative (Inputs(1): series of numeric values; Outputs(1): single numeric value)
●
●
●
●
●
●
●
●
●
E.g.,
Average
Count
Count Distinct
Maximum
Minimum
Median
Mode
Sum
Standard Deviation
"What is the average annual revenue?"
Aggregation Per Group (Inputs(2): series of numeric values, series of categorical values;
Outputs(2): series of numeric values, series of unique categorical values)
●
Same aggregation operations as above, but grouped by something
E.g.,
"What is the average annual revenue per office location?"
Binary Logical (Inputs(2): single boolean values; Outputs(1): single boolean value)
●
●
And
Or
E.g.,
"Have Sally and Keith both sold over 100 units this quarter?"
Unary Logical (Inputs(1): single boolean value; Outputs(1): single boolean value)
●
Not
E.g.,
"Have neither Sally nor Keith sold over 100 units?"
Binary Logical Comparison (Inputs(2): single numeric values; Outputs(1) single boolean value)
●
Equals **Inputs may be any type, not just numeric
●
Greater Than
●
Greater Than or Equal
●
Less Than
●
Less Than or Equal
E.g.,
"Has Sally sold more than 100 units?"
Ternary Logical Comparison (Inputs(3): single numeric values; Outputs(1) single boolean value)
●
E.g.,
Between
"Has Keith sold between 100 and 200 units?"
Special Operations
●
Retrieve Data (Inputs(2): entity, list of attributes; Outputs(1): table)
●
Filter (Inputs(2): table, filter string; Outputs(1): table)
●
Limit (Inputs(2): table, single discrete numeric value; Outputs(1): table)
●
Sort (Inputs(3): table, series of values, direction string; Outputs(1): table)
E.g.,
"Who are the top three golfers by handicap younger than 40?" (retrieval of golf entity, filter
by age, sort by handicap ascending, limit to 3)
Set (Inputs(2): tables; Outputs(1): table)
●
Union
●
Intersection
●
Set difference
E.g.,
"What are the names and ages of all salespeople and all administrators?"
Temporal Superlative (Inputs(1): series of datetime values; Outputs(1): single numeric value)
●
●
●
E.g.,
Earliest
Latest
MostFrequentTime
"What was the most recent appointment?"
Temporal Superlative Per Group (Inputs(2): series of datetime values, series of categorical
datetime values, series of unique categorical values)
●
Same temporal superlative operations as above, but grouped by something
E.g.,
"What was the most recent sale for each salesperson?"
Binary Temporal Logical Comparison (Inputs(2): single datetime values; Outputs(1) single
boolean value)
●
Equals Time
●
After
●
On or After
●
Before
●
On or Before
E.g.,
"Was Sally's last sale before Keith's?"
Ternary Temporal Logical Comparison (Inputs(3): single datetime values; Outputs(1) single
boolean value)
●
Between Time
E.g.,
"How many units has Sally sold this month?"
