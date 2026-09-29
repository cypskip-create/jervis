# Attach Jervis to an MT5 chart

`mt5/JervisMultiMarketEA.mq5` is the native, chart-attached demo EA. One copy on one chart scans the configured symbols; it does not need the Python runner. Its current entry model is a self-contained M15 EMA trend plus M5 pullback/rejection confirmation. This is a simpler native port of the current runner's trend and confirmation concepts, not an exact port of the Python gold/FX state machines.

## Compile and attach

1. Open the **Jervis MT5 Demo Portable** terminal and sign in to the demo account.
2. In MT5, open **Tools → MetaQuotes Language Editor** (or press **F4**).
3. In MetaEditor, open the source file at `mt5/JervisMultiMarketEA.mq5` in the repository, or open the installed copy at `.mt5-jervis-demo/MQL5/Experts/JervisMultiMarketEA.mq5`.
4. Compile with **F7**. Continue only when the toolbox reports **0 errors** and an `.ex5` output file is created beside the source.
5. In MT5, open **Navigator → Expert Advisors**, right-click and choose **Refresh** if needed.
6. Drag **JervisMultiMarketEA** onto any chart. Only one chart attachment is needed; its timer scans the default list: XAUUSDz, EURUSDz, GBPUSDz, USDJPYz, AUDUSDz, USDCADz, USDCHFz, EURGBPz, EURJPYz and GBPJPYz.
7. In the EA properties, keep `InpAutoTrade=true` to submit demo orders when all entry and risk checks pass. Enable **Allow algorithmic trading** for the EA and on MT5's toolbar. The toolbar Algo Trading button should be green and the chart should show the EA's smiling status icon.
8. Check the chart status text and **Toolbox → Experts** for scan state, blocked reasons and order results.

## Built-in limits and stop control

- Refuses non-demo accounts and servers that do not contain `ExnessKE-MT5Trial10` by default.
- Risks at most 0.25% of equity per order, floors volume to broker steps and rejects a broker minimum lot that would exceed the budget.
- Requires a structural stop and target, with minimum reward/risk of 1.5 for FX and 2.5 for gold.
- Filters spread at 2.0 pips for FX and 0.75 price units for gold; blocks entries after 1% daily loss, 2% weekly loss, or 5% decline from the EA's stored peak equity.
- Allows at most one open account position, including manual positions. It does not modify or close an existing position.
- To stop future scans and entries, right-click the chart, choose **Expert Advisors → Remove** (or toggle Algo Trading off). This EA does not automatically close a position already opened; manage that position in MT5.

Do not run this EA and the Python auto-trader at the same time. The Python runner also routes demo orders, and separate processes cannot coordinate their one-position limit. Before switching, stop the Python runner and confirm there are no open positions.

The EA has not been broker-compiled or exercised in the Strategy Tester yet. Compile it and confirm the demo server and symbol suffixes match your terminal before enabling `InpAutoTrade`.
