"""
Tests for merge_stock_hops module

Simple tests for the stock-level HOPS merger functionality.
"""

import pytest
import os
import sys

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from easyhops.merge_stock_hops import StockHopsMerger


class TestStockHopsMerger:
    """Test StockHopsMerger integration"""

    def test_load_nesting_json(self):
        """Test loading nesting JSON"""
        test_json = os.path.join(
            os.path.dirname(__file__),
            "..",
            "src",
            "test_files",
            "2811_whole_model",
            "2811_whole_model_nesting.json",
        )

        if os.path.exists(test_json):
            hop_dir = os.path.join(
                os.path.dirname(__file__),
                "..",
                "src",
                "test_files",
                "2811_whole_model",
                "2811_whole_model",
            )

            merger = StockHopsMerger(test_json, hop_dir)
            assert merger.stock_info is not None
            assert "length" in merger.stock_info
            assert len(merger.hop_files) > 0
        else:
            pytest.skip("Test data not found")
