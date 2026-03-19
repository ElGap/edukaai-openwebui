"""
title: EdukaAI Export
author: ElGap
author_url: https://github.com/ElGap
git_url: https://github.com/ElGap/edukaai-openwebui.git
description: Export conversation pairs to EdukaAI for LLM fine-tuning dataset management. One-click capture of high-quality training examples.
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
    """Action function to export message pairs to EdukaAI."""
    
    class Valves(BaseModel):
        """Configuration valves for EdukaAI integration."""
        
        EDUKAAI_ENDPOINT: str = Field(
            default="http://host.docker.internal:3030",
            description="EdukaAI server URL. For Docker: use 'http://host.docker.internal:3030' (macOS/Windows) or your host IP (Linux). For native: 'http://localhost:3030'"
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
        """Export the last message pair to EdukaAI."""
        try:
            print(f"[EdukaAI] Starting export...")
            print(f"[EdukaAI] Body keys: {list(body.keys())}")
            
            # Extract messages
            messages = body.get("messages", [])
            print(f"[EdukaAI] Total messages: {len(messages)}")
            
            if len(messages) < 2:
                print("[EdukaAI] ERROR: Not enough messages")
                await self._emit_error(__event_emitter__, "No conversation to export. Need at least 2 messages.")
                return None
            
            # Find last assistant message
            last_assistant_idx = -1
            for i in range(len(messages) - 1, -1, -1):
                if messages[i].get("role") == "assistant":
                    last_assistant_idx = i
                    break
            
            if last_assistant_idx == -1:
                print("[EdukaAI] ERROR: No assistant message found")
                await self._emit_error(__event_emitter__, "No assistant response found to export.")
                return None
            
            # Find preceding user message
            last_user_idx = -1
            for i in range(last_assistant_idx - 1, -1, -1):
                if messages[i].get("role") == "user":
                    last_user_idx = i
                    break
            
            if last_user_idx == -1:
                print("[EdukaAI] ERROR: No user message found before assistant")
                await self._emit_error(__event_emitter__, "No user message found for this response.")
                return None
            
            # Extract content
            user_msg = messages[last_user_idx]
            assistant_msg = messages[last_assistant_idx]
            
            instruction = self._extract_content(user_msg)
            output = self._extract_content(assistant_msg)
            
            print(f"[EdukaAI] Instruction: {instruction[:50]}...")
            print(f"[EdukaAI] Output: {output[:50]}...")
            
            if not instruction or not output:
                print("[EdukaAI] ERROR: Empty content")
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
            
            print(f"[EdukaAI] Record built, exporting...")
            
            # Export to EdukaAI
            return await self._export_to_edukaai(__event_emitter__, record)
            
        except Exception as e:
            error_msg = f"Export error: {str(e)}"
            print(f"[EdukaAI] {error_msg}")
            import traceback
            print(f"[EdukaAI] Traceback: {traceback.format_exc()}")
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
        """Send the record to EdukaAI."""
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
            print(f"[EdukaAI] Sending to: {endpoint}")
            print(f"[EdukaAI] Payload: {json.dumps(payload, indent=2)}")
            
            # First test if EdukaAI is reachable
            try:
                health_check = requests.get(f"{self.valves.EDUKAAI_ENDPOINT.rstrip('/')}/api/health", timeout=5)
                print(f"[EdukaAI] Health check: {health_check.status_code}")
            except Exception as e:
                print(f"[EdukaAI] Health check failed: {e}")
            
            response = requests.post(
                endpoint,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )
            
            print(f"[EdukaAI] Response status: {response.status_code}")
            print(f"[EdukaAI] Response headers: {dict(response.headers)}")
            
            if response.status_code == 200:
                try:
                    result = response.json()
                    print(f"[EdukaAI] Full response: {json.dumps(result, indent=2)}")
                    
                    # Check if EdukaAI actually processed it
                    if result.get("success"):
                        # Stats are nested under capture.summary
                        capture = result.get("capture", {})
                        summary = capture.get("summary", {})
                        
                        created = summary.get("created", 0)
                        failed = summary.get("failed", 0)
                        skipped = summary.get("skipped", 0)
                        total = summary.get("total", 0)
                        
                        print(f"[EdukaAI] Summary - created: {created}, failed: {failed}, skipped: {skipped}, total: {total}")
                        
                        if created > 0 or total > 0:
                            message = f"Success: Exported to EdukaAI! {created} sample(s) saved."
                            if skipped > 0:
                                message += f" ({skipped} skipped)"
                            await self._emit_success(__event_emitter__, message)
                        elif failed > 0:
                            error_details = result.get("errors", [])
                            error_msg = f"Error: EdukaAI failed to save: {error_details}"
                            print(f"[EdukaAI] {error_msg}")
                            await self._emit_error(__event_emitter__, error_msg)
                        else:
                            await self._emit_warning(__event_emitter__, "EdukaAI returned success but no samples were imported.")
                    else:
                        error_msg = f"Error: EdukaAI error: {result.get('message', 'Unknown error')}"
                        print(f"[EdukaAI] {error_msg}")
                        await self._emit_error(__event_emitter__, error_msg)
                except json.JSONDecodeError:
                    error_text = response.text
                    print(f"[EdukaAI] Invalid JSON response: {error_text[:500]}")
                    await self._emit_error(__event_emitter__, f"Error: Invalid response from EdukaAI: {error_text[:100]}")
            else:
                error_text = response.text[:500]
                print(f"[EdukaAI] Error response ({response.status_code}): {error_text}")
                await self._emit_error(__event_emitter__, f"Error: EdukaAI error {response.status_code}: {error_text[:100]}")
                
        except requests.exceptions.ConnectionError:
            print(f"[EdukaAI] Connection error to {self.valves.EDUKAAI_ENDPOINT}")
            await self._emit_error(__event_emitter__, f"Error: Cannot connect to EdukaAI at {self.valves.EDUKAAI_ENDPOINT}")
        except requests.exceptions.Timeout:
            print("[EdukaAI] Timeout error")
            await self._emit_error(__event_emitter__, "Error: Connection timed out.")
        except Exception as e:
            print(f"[EdukaAI] Export error: {str(e)}")
            await self._emit_error(__event_emitter__, f"Error: Export failed: {str(e)}")
    
    async def _emit_success(self, emitter, message: str):
        """Emit success notification."""
        print(f"[EdukaAI] SUCCESS: {message}")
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
                print(f"[EdukaAI] Error emitting success: {e}")
    
    async def _emit_error(self, emitter, message: str):
        """Emit error notification."""
        print(f"[EdukaAI] ERROR: {message}")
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
                print(f"[EdukaAI] Error emitting error: {e}")
    
    async def _emit_warning(self, emitter, message: str):
        """Emit warning notification."""
        print(f"[EdukaAI] WARNING: {message}")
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
                print(f"[EdukaAI] Error emitting warning: {e}")
