"""
title: EdukaAI Export
author: ElGap
author_url: https://github.com/ElGap
git_url: https://github.com/ElGap/ai-curator-openwebui.git
description: Export conversation pairs to AU Curator for LLM fine-tuning dataset management. One-click capture of high-quality training examples.
required_open_webui_version: 0.3.0
version: 0.1.0-beta.0
license: MIT
requirements: requests
"""

import requests
import json
from pydantic import BaseModel, Field
from typing import Optional, List


class Action:
    """Action function to export message pairs to AI Curator."""
    
    class Valves(BaseModel):
        """Configuration valves for AI Curator integration."""
        
        EDUKAAI_ENDPOINT: str = Field(
            default="http://host.docker.internal:3333",
            description="AI Curator server URL. For Docker: use 'http://host.docker.internal:3333' (macOS/Windows) or your host IP (Linux). For native: 'http://localhost:3030'"
        )
        
        EDUKAAI_DATASET_ID: Optional[int] = Field(
            default=None,
            description="Target dataset ID (leave empty for default)"
        )
        
        DEFAULT_CATEGORY: str = Field(
            default="general",
            description="Default category for samples"
        )
        
        DEFAULT_QUALITY: int = Field(
            default=4,
            ge=1,
            le=5,
            description="Default quality (1-5)"
        )
        
        AUTO_APPROVE: bool = Field(
            default=False,
            description="Auto-approve samples"
        )
    
    def __init__(self):
        self.valves = self.Valves()
    
    async def action(
        self,
        body: dict,
        __event_emitter__=None
    ) -> Optional[dict]:
        """Export the last message pair to AI Curator."""
        try:
            print(f"[AI Curator] Starting export...")
            print(f"[AI Curator] Body keys: {list(body.keys())}")
            
            # Extract messages
            messages = body.get("messages", [])
            print(f"[AI Curator] Total messages: {len(messages)}")
            
            if len(messages) < 2:
                print("[AI Curator] ERROR: Not enough messages")
                await self._emit_error(__event_emitter__, "No conversation to export. Need at least 2 messages.")
                return None
            
            # Find last assistant message
            last_assistant_idx = -1
            for i in range(len(messages) - 1, -1, -1):
                if messages[i].get("role") == "assistant":
                    last_assistant_idx = i
                    break
            
            if last_assistant_idx == -1:
                print("[AI Curator] ERROR: No assistant message found")
                await self._emit_error(__event_emitter__, "No assistant response found to export.")
                return None
            
            # Find preceding user message
            last_user_idx = -1
            for i in range(last_assistant_idx - 1, -1, -1):
                if messages[i].get("role") == "user":
                    last_user_idx = i
                    break
            
            if last_user_idx == -1:
                print("[AI Curator] ERROR: No user message found before assistant")
                await self._emit_error(__event_emitter__, "No user message found for this response.")
                return None
            
            # Extract content
            user_msg = messages[last_user_idx]
            assistant_msg = messages[last_assistant_idx]
            
            instruction = self._extract_content(user_msg)
            output = self._extract_content(assistant_msg)
            
            print(f"[AI Curator] Instruction: {instruction[:50]}...")
            print(f"[AI Curator] Output: {output[:50]}...")
            
            if not instruction or not output:
                print("[AI Curator] ERROR: Empty content")
                await self._emit_error(__event_emitter__, "Cannot export - empty message content.")
                return None
            
            # Find system prompt
            system_prompt = None
            for msg in messages:
                if msg.get("role") == "system":
                    system_prompt = self._extract_content(msg)
                    break
            
            # Get model info
            model_info = body.get("model", "unknown")
            model_name = model_info if isinstance(model_info, str) else model_info.get("id", "unknown")
            
            # Build record
            record = {
                "instruction": instruction,
                "output": output,
                "category": self.valves.DEFAULT_CATEGORY,
                "qualityRating": self.valves.DEFAULT_QUALITY,
                "tags": [],
                "context": {
                    "model": {"name": model_name},
                    "files": []
                }
            }
            
            if system_prompt:
                record["systemPrompt"] = system_prompt
            
            print(f"[AI Curator] Record built, exporting...")
            
            # Export to AI Curator
            return await self._export_to_edukaai(__event_emitter__, record)
            
        except Exception as e:
            error_msg = f"Export error: {str(e)}"
            print(f"[AI Curator] {error_msg}")
            import traceback
            print(f"[AI Curator] Traceback: {traceback.format_exc()}")
            await self._emit_error(__event_emitter__, error_msg)
            return None
    
    def _extract_content(self, message: dict) -> str:
        """Extract text content from a message."""
        content = message.get("content", "")
        
        # Handle list format (new OpenAI format)
        if isinstance(content, list):
            text_parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    text_parts.append(item.get("text", ""))
                elif isinstance(item, str):
                    text_parts.append(item)
            content = " ".join(text_parts)
        
        return str(content) if content else ""
    
    async def _export_to_edukaai(self, __event_emitter__, record: dict) -> None:
        """Send the record to AI Curator."""
        try:
            payload = {
                "source": "openwebui",
                "apiVersion": "1.0",
                "records": [record],
                "options": {
                    "autoApprove": self.valves.AUTO_APPROVE,
                    "skipDuplicates": True
                }
            }
            
            if self.valves.EDUKAAI_DATASET_ID:
                payload["options"]["datasetId"] = self.valves.EDUKAAI_DATASET_ID
            
            endpoint = f"{self.valves.EDUKAAI_ENDPOINT.rstrip('/')}/api/capture"
            print(f"[AI Curator] Sending to: {endpoint}")
            print(f"[AI Curator] Payload: {json.dumps(payload, indent=2)}")
            
            # First test if AI Curator is reachable
            try:
                health_check = requests.get(f"{self.valves.EDUKAAI_ENDPOINT.rstrip('/')}/api/health", timeout=5)
                print(f"[AI Curator] Health check: {health_check.status_code}")
            except Exception as e:
                print(f"[AI Curator] Health check failed: {e}")
            
            response = requests.post(
                endpoint,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )
            
            print(f"[AI Curator] Response status: {response.status_code}")
            print(f"[AI Curator] Response headers: {dict(response.headers)}")
            
            if response.status_code == 200:
                try:
                    result = response.json()
                    print(f"[AI Curator] Full response: {json.dumps(result, indent=2)}")
                    
                    # Check if AI Curator actually processed it
                    if result.get("success"):
                        # Stats are nested under capture.summary
                        capture = result.get("capture", {})
                        summary = capture.get("summary", {})
                        
                        created = summary.get("created", 0)
                        failed = summary.get("failed", 0)
                        skipped = summary.get("skipped", 0)
                        total = summary.get("total", 0)
                        
                        print(f"[AI Curator] Summary - created: {created}, failed: {failed}, skipped: {skipped}, total: {total}")
                        
                        if created > 0 or total > 0:
                            message = f"Success: Exported to AI Curator! {created} sample(s) saved."
                            if skipped > 0:
                                message += f" ({skipped} skipped)"
                            await self._emit_success(__event_emitter__, message)
                        elif failed > 0:
                            error_details = result.get("errors", [])
                            error_msg = f"Error: AI Curator failed to save: {error_details}"
                            print(f"[AI Curator] {error_msg}")
                            await self._emit_error(__event_emitter__, error_msg)
                        else:
                            await self._emit_warning(__event_emitter__, "AI Curator returned success but no samples were imported.")
                    else:
                        error_msg = f"Error: AI Curator error: {result.get('message', 'Unknown error')}"
                        print(f"[AI Curator] {error_msg}")
                        await self._emit_error(__event_emitter__, error_msg)
                except json.JSONDecodeError:
                    error_text = response.text
                    print(f"[AI Curator] Invalid JSON response: {error_text[:500]}")
                    await self._emit_error(__event_emitter__, f"Error: Invalid response from AI Curator: {error_text[:100]}")
            else:
                error_text = response.text[:500]
                print(f"[AI Curator] Error response ({response.status_code}): {error_text}")
                await self._emit_error(__event_emitter__, f"Error: AI Curator error {response.status_code}: {error_text[:100]}")
                
        except requests.exceptions.ConnectionError:
            print(f"[AI Curator] Connection error to {self.valves.EDUKAAI_ENDPOINT}")
            await self._emit_error(__event_emitter__, f"Error: Cannot connect to AI Curator at {self.valves.EDUKAAI_ENDPOINT}")
        except requests.exceptions.Timeout:
            print("[AI Curator] Timeout error")
            await self._emit_error(__event_emitter__, "Error: Connection timed out.")
        except Exception as e:
            print(f"[AI Curator] Export error: {str(e)}")
            await self._emit_error(__event_emitter__, f"Error: Export failed: {str(e)}")
    
    async def _emit_success(self, emitter, message: str):
        """Emit success notification."""
        print(f"[AI Curator] SUCCESS: {message}")
        if emitter:
            try:
                await emitter({
                    "type": "status",
                    "data": {
                        "description": message,
                        "done": True,
                        "status": "success"
                    }
                })
            except Exception as e:
                print(f"[AI Curator] Error emitting success: {e}")
    
    async def _emit_error(self, emitter, message: str):
        """Emit error notification."""
        print(f"[AI Curator] ERROR: {message}")
        if emitter:
            try:
                await emitter({
                    "type": "status",
                    "data": {
                        "description": message,
                        "done": True,
                        "status": "error"
                    }
                })
            except Exception as e:
                print(f"[AI Curator] Error emitting error: {e}")
    
    async def _emit_warning(self, emitter, message: str):
        """Emit warning notification."""
        print(f"[AI Curator] WARNING: {message}")
        if emitter:
            try:
                await emitter({
                    "type": "status",
                    "data": {
                        "description": message,
                        "done": True,
                        "status": "warning"
                    }
                })
            except Exception as e:
                print(f"[AI Curator] Error emitting warning: {e}")
