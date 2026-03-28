"""
Config Manager
Beheert het laden en opslaan van instellingen in JSON
"""

import json
import os
from typing import Any, Dict, List


class ConfigManager:
    """Beheert applicatie configuratie uit JSON bestand"""
    
    def __init__(self, config_filename: str = "config.json"):
        """
        Initialiseer config manager
        
        Args:
            config_filename: Naam van config bestand (default: config.json)
        """
        self.config_filename = config_filename
        self.config_path = config_filename
        self._config: Dict[str, Any] = {}
        
        # Standaard configuratie
        self.default_config: Dict[str, Any] = {
            "layout": 3,                    # Grid layout (3, 4, 6, etc)
            "layout_rows": 3,               # Grid rows
            "layout_cols": 3,               # Grid cols
            "tiles": [],                    # Lijst van tile instellingen
            "presets": {},                  # Opgeslagen layouts
            "web_auth_user": "admin",       # Web auth gebruiker
            "web_auth_pass": "1234",        # Web auth wachtwoord
        }
    
    def load(self) -> Dict[str, Any]:
        """
        Laad config uit JSON bestand
        Gebruikt defaults als bestand niet bestaat
        
        Returns:
            Dict met configuratie
        """
        config = self.default_config.copy()
        
        # Laad uit bestand als het bestaat
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    config.update(loaded)
            except Exception as e:
                print(f"❌ Config laden mislukt: {e}")
        
        # Zorg dat alle vereiste velden aanwezig zijn
        if "presets" not in config:
            config["presets"] = {}
        if "tiles" not in config:
            config["tiles"] = []

        # Zorg dat layout_rows/layout_cols geldige waarden hebben
        layout_fallback = config.get("layout") or 3
        if not config.get("layout_rows"):
            config["layout_rows"] = layout_fallback
        if not config.get("layout_cols"):
            config["layout_cols"] = layout_fallback
        
        # Normaliseer tile data
        self._normalize_tiles(config["tiles"])
        
        # Normaliseer presets
        for preset_name in config["presets"]:
            if "tiles" in config["presets"][preset_name]:
                self._normalize_tiles(config["presets"][preset_name]["tiles"])
        
        self._config = config
        return config
    
    def _normalize_tiles(self, tile_list: List[Dict[str, Any]]) -> None:
        """
        Voegt default velden toe aan tiles die ontbreken
        
        Args:
            tile_list: Lijst van tile dicts
        """
        for tile in tile_list:
            # Voeg default values toe als ze ontbreken
            if "slot" not in tile:
                tile["slot"] = -1
            if "span_rows" in tile or "span_cols" in tile:
                span_rows = int(tile.get("span_rows", 1))
                span_cols = int(tile.get("span_cols", 1))
                tile["span_rows"] = span_rows
                tile["span_cols"] = span_cols
                tile["span"] = int(tile.get("span", max(span_rows, span_cols)))
            else:
                if "span" not in tile:
                    tile["span"] = 1
                tile["span_rows"] = int(tile.get("span", 1))
                tile["span_cols"] = int(tile.get("span", 1))
    
    def save(self, data: Dict[str, Any]) -> bool:
        """
        Sla config op naar JSON bestand
        
        Args:
            data: Config dict om op te slaan
            
        Returns:
            True als succesvol, False bij error
        """
        try:
            # Maak schone kopie zonder interne velden
            clean_data = json.loads(json.dumps(data))
            
            # Verwijder temporary velden
            for tile in clean_data.get('tiles', []):
                if '_dirty' in tile:
                    del tile['_dirty']
            
            # Schrijf naar bestand
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(clean_data, f, indent=2)
            
            self._config = clean_data
            return True
            
        except Exception as e:
            print(f"❌ Config opslaan mislukt: {e}")
            return False
    
    def get(self, key: str, default: Any = None) -> Any:
        """
        Krijg waarde uit config
        
        Args:
            key: Config sleutel
            default: Standaardwaarde als sleutel niet bestaat
            
        Returns:
            Config waarde of default
        """
        return self._config.get(key, default)
    
    def set(self, key: str, value: Any) -> None:
        """
        Zet waarde in config (laadt niet automatisch op naar schijf)
        
        Args:
            key: Config sleutel
            value: Nieuwe waarde
        """
        self._config[key] = value
    
    def is_default_path(self) -> bool:
        """
        Check of config pad het default pad is
        
        Returns:
            True als pad == "config.json"
        """
        return self.config_path == self.config_filename
    
    def __getitem__(self, key: str) -> Any:
        """Ondersteun dict-like access: cfg['layout']"""
        return self._config[key]
    
    def __setitem__(self, key: str, value: Any) -> None:
        """Ondersteun dict-like assignment: cfg['layout'] = 4"""
        self._config[key] = value
    
    def __contains__(self, key: str) -> bool:
        """Ondersteun 'in' operator: 'layout' in cfg"""
        return key in self._config
