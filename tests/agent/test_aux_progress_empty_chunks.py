import pytest
from types import SimpleNamespace
from unittest.mock import patch

from agent.auxiliary_client import _ChatStreamAccumulator

def test_feed_empty_chunks_do_not_notify_progress():
    aggregator = _ChatStreamAccumulator()
    
    with patch("agent.auxiliary_client._notify_aux_progress") as mock_notify:
        # Empty chunk (e.g. keep-alive or only role)
        aggregator.feed(SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning=None, tool_calls=None))]))
        mock_notify.assert_not_called()
        
        # Chunk with usage only
        aggregator.feed(SimpleNamespace(usage=SimpleNamespace(total_tokens=10), choices=[]))
        mock_notify.assert_called_once()
        mock_notify.reset_mock()
        
        # Chunk with content
        aggregator.feed(SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="hello"))]))
        mock_notify.assert_called_once()
        mock_notify.reset_mock()
        
        # Chunk with tool call
        aggregator.feed(SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(tool_calls=[SimpleNamespace(index=0)]))]))
        mock_notify.assert_called_once()
        mock_notify.reset_mock()
