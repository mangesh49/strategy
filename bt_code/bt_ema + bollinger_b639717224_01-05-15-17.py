```python
from backtesting import Backtest, Strategy
from backtesting.lib import crossover, resample_apply
from backtesting.test import SMA
import pandas as pd
import numpy as np

class EMABollingerStrategy(Strategy):
    # Strategy parameters
    fast_ema_period = 20
    slow_ema_period = 50
    bb_period = 20
    bb_std = 2
    atr_period = 14
    volume_ma_period = 20
    
    # Risk management parameters
    risk_per_trade = 0.01  # 1% risk per trade
    max_positions = 3
    daily_loss_limit = 0.05  # 5% daily loss limit
    max_consecutive_losses = 2
    lookback_losses = 5
    
    # Exit parameters
    tp_multiplier = 1.5
    sl_multiplier = 1.0
    trail_activation_atr = 1.0
    trail_distance_atr = 0.5
    max_bars_held = 10
    
    def init(self):
        # Calculate indicators
        close = self.data.Close
        high = self.data.High
        low = self.data.Low
        volume = self.data.Volume
        
        # EMAs
        self.fast_ema = self.I(SMA, close, self.fast_ema_period)
        self.slow_ema = self.I(SMA, close, self.slow_ema_period)
        
        # Bollinger Bands
        self.bb_middle = self.I(SMA, close, self.bb_period)
        bb_std = self.I(lambda x: pd.Series(x).rolling(self.bb_period).std(), close)
        self.bb_upper = self.I(lambda x, y: x + y * self.bb_std, self.bb_middle, bb_std)
        self.bb_lower = self.I(lambda x, y: x - y * self.bb_std, self.bb_middle, bb_std)
        
        # ATR
        tr = np.maximum(
            high - low,
            np.maximum(
                abs(high - close.shift(1)),
                abs(low - close.shift(1))
            )
        )
        self.atr = self.I(SMA, tr, self.atr_period)
        
        # Volume MA
        self.volume_ma = self.I(SMA, volume, self.volume_ma_period)
        
        # Track trade statistics
        self.trade_history = []
        self.daily_pnl = 0
        self.consecutive_losses = 0
        self.active_positions = 0
        
        # Track highest high/lowest low for trailing stops
        self.highest_high = None
        self.lowest_low = None
        
    def next(self):
        current_idx = len(self.data) - 1
        
        # Skip if we don't have enough data
        if current_idx < max(self.slow_ema_period, self.bb_period, self.atr_period):
            return
        
        # Check daily loss limit
        if self.daily_pnl <= -self.daily_loss_limit * self.equity:
            return
        
        # Check maximum positions
        if self.active_positions >= self.max_positions:
            return
        
        # Check consecutive losses
        recent_trades = self.trade_history[-self.lookback_losses:] if self.trade_history else []
        recent_losses = sum(1 for trade in recent_trades if trade['pnl'] < 0)
        if recent_losses >= self.max_consecutive_losses:
            return
        
        # Get current values
        close = self.data.Close[-1]
        high = self.data.High[-1]
        low = self.data.Low[-1]
        volume = self.data.Volume[-1]
        
        fast_ema = self.fast_ema[-1]
        slow_ema = self.slow_ema[-1]
        bb_upper = self.bb_upper[-1]
        bb_lower = self.bb_lower[-1]
        atr = self.atr[-1]
        volume_ma = self.volume_ma[-1]
        
        # Previous values for confirmation
        prev_close = self.data.Close[-2] if current_idx > 0 else close
        prev_low = self.data.Low[-2] if current_idx > 0 else low
        prev_high = self.data.High[-2] if current_idx > 0 else high
        prev_bb_lower = self.bb_lower[-2] if current_idx > 0 else bb_lower
        prev_bb_upper = self.bb_upper[-2] if current_idx > 0 else bb_upper
        
        # Check for long entry
        if not self.position:
            # Long entry conditions
            trend_up = close > slow_ema and fast_ema > slow_ema
            bb_touch = low <= bb_lower
            prev_touch = prev_low <= prev_bb_lower
            curr_inside = close > bb_lower
            volume_ok = volume > volume_ma
            
            if trend_up and bb_touch and prev_touch and curr_inside and volume_ok:
                # Calculate position size
                entry_price = close
                stop_price = entry_price - atr * self.sl_multiplier
                risk_amount = self.equity * self.risk_per_trade
                risk_per_share = abs(entry_price - stop_price)
                position_size = risk_amount / risk_per_share
                
                # Cap position size at 10% of capital
                max_size = (self.equity * 0.1) / entry_price
                position_size = min(position_size, max_size)
                
                # Place buy order
                self.buy(size=position_size, sl=stop_price)
                self.active_positions += 1
                
                # Initialize trailing stop tracking
                self.highest_high = high
                self.entry_bar = current_idx
                self.entry_price = entry_price
                
            # Short entry conditions
            trend_down = close < slow_ema and fast_ema < slow_ema
            bb_touch_short = high >= bb_upper
            prev_touch_short = prev_high >= prev_bb_upper
            curr_inside_short = close < bb_upper
            
            if trend_down and bb_touch_short and prev_touch_short and curr_inside_short and volume_ok:
                # Calculate position size
                entry_price = close
                stop_price = entry_price + atr * self.sl_multiplier
                risk_amount = self.equity * self.risk_per_trade
                risk_per_share = abs(entry_price - stop_price)
                position_size = risk_amount / risk_per_share
                
                # Cap position size at 10% of capital
                max_size = (self.equity * 0.1) / entry_price
                position_size = min(position_size, max_size)
                
                # Place sell order
                self.sell(size=position_size, sl=stop_price)
                self.active_positions += 1
                
                # Initialize trailing stop tracking
                self.lowest_low = low
                self.entry_bar = current_idx
                self.entry_price = entry_price
        
        # Manage existing positions
        if self.position:
            bars_held = current_idx - self.entry_bar
            
            # Update highest high/lowest low for trailing stops
            if self.position.is_long:
                self.highest_high = max(self.highest_high, high)
                
                # Check for trend reversal exit
                if fast_ema < slow_ema:
                    self.position.close()
                    self.active_positions -= 1
                    return
                
                # Time stop
                if bars_held >= self.max_bars_held:
                    self.position.close()
                    self.active_positions -= 1
                    return
                
                # Take profit
                tp_price = self.entry_price + atr * self.tp_multiplier
                if high >= tp_price:
                    self.position.close()
                    self.active_positions -= 1
                    return
                
                # Trailing stop activation
                if self.highest_high >= self.entry_price + atr * self.trail_activation_atr:
                    trail_stop = self.highest_high - atr * self.trail_distance_atr
                    if low <= trail_stop:
                        self.position.close()
                        self.active_positions -= 1
                        return
                    # Update stop loss to trailing stop
                    self.position.sl = trail_stop
            
            elif self.position.is_short:
                self.lowest_low = min(self.lowest_low, low)
                
                # Check for trend reversal exit
                if fast_ema > slow_ema:
                    self.position.close()
                    self.active_positions -= 1
                    return
                
                # Time stop
                if bars_held >= self.max_bars_held:
                    self.position.close()
                    self.active_positions -= 1
                    return
                
                # Take profit
                tp_price = self.entry_price - atr * self.tp_multiplier
                if low <= tp_price:
                    self.position.close()
                    self.active_positions -= 1
                    return
                
                # Trailing stop activation
                if self.lowest_low <= self.entry_price - atr * self.trail_activation_atr:
                    trail_stop = self.lowest_low + atr * self.trail_distance_atr
                    if high >= trail_stop:
                        self.position.close()
                        self.active_positions -= 1
                        return
                    # Update stop loss to trailing stop
                    self.position.sl = trail_stop
    
    def notify_trade(self, trade):
        """Record trade when it closes"""
        if trade.is_closed:
            pnl = trade.pl
            self.trade_history.append({
                'entry': trade.entry_time,
                'exit': trade.exit_time,
                'pnl': pnl,
                'size': trade.size,
                'entry_price': trade.entry_price,
                'exit_price': trade.exit_price
            })
            
            # Update daily P&L (simplified - in reality would reset daily)
            self.daily_pnl += pnl
            
            # Update consecutive losses counter
            if pnl < 0:
                self.consecutive_losses += 1
            else:
                self.consecutive_losses = 0

# Example usage:
if __name__ == "__main__":
    # Load your data here
    # data = pd.read_csv('your_data.csv', parse_dates=True, index_col=0)
    
    # For testing with sample data
    from backtesting.test import GOOG
    
    bt = Backtest(
        GOOG,
        EMABollingerStrategy,
        cash=10000,
        commission=0.001,  # 0.1% commission
        exclusive_orders=True
    )
    
    # Run backtest
    stats = bt.run()
    print(stats)
    
    # Plot results
    bt.plot()
```