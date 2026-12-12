"""Stress-test model for vehicles that hold ICP.

Modules:
    market      constant-product pool and the market price with persistent own impact
    paths       price paths (historical CSV, synthetic crash)
    leveraged   design A: leveraged DeFi vault with liquidations
    redeemable  design D: shares redeemable in kind against the vault
    senior      design B: senior tranche with a fixed payout from a stablecoin reserve
    buyback     design C: oracle-triggered buyback, oracle push and front-running attacks
    bootstrap   block bootstrap of daily returns (down phases, control)
"""
