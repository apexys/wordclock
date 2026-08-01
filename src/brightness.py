from machine import ADC
adc = ADC(0)


def read_brightness(dark_limit=10000, bright_limit=3000000, min_brightness=0.1, max_brightness=1.0):
    """
    Maps an ADC reading to a brightness value between min_brightness and max_brightness.
    
    Defaults map:
      10000 -> 0.1 (10% brightness)
      3000000 -> 1.0 (100% brightness)
    """
    adc_uv = adc.read_uv()
    # Clamp to prevent out-of-range values from causing negative/over 1.0 outputs
    clamped_adc = max(min(adc_uv, bright_limit), dark_limit)
    
    # Linear interpolation formula
    return min_brightness + (clamped_adc - dark_limit) / (bright_limit - dark_limit) * (max_brightness - min_brightness)
