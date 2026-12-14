#!/usr/bin/env ruby
# Inject (or update) the URGE_Web_Bridge Ruby script right before Main in Data/Scripts.rvdata2.
# Usage: ruby tools/inject_web_bridge.rb <path/to/Data/Scripts.rvdata2>

require 'zlib'

BRIDGE_NAME = "URGE_Web_Bridge"
BRIDGE_CODE = <<~'RUBY'
#==============================================================================
# URGE Web Bridge — Minimap + Cheat/Trainer + RGSSGetUTF8 bridge via /tmp MEMFS
#==============================================================================
module URGEWebBridge
  STATE_PATH    = "/tmp/urge_state.json"
  PASSABLE_PATH = "/tmp/urge_passable.json"
  MAPS_PATH     = "/tmp/urge_maps.json"
  CMD_PATH      = "/tmp/urge_cmd.txt"
  RES_PATH      = "/tmp/urge_res.txt"

  @tick = 0
  @last_map_id = -1
  @maps_dumped = false
  @god_mode = false
  @no_enc = false
  @speed = 1

  def self.esc(str)
    s = str.to_s.encode("UTF-8", invalid: :replace, undef: :replace, replace: "?")
    s.gsub("\\", "\\\\").gsub('"', '\\"').gsub("\n", "\\n").gsub("\r", "").gsub("\t", " ")
  end

  def self.dump_maps_once
    return if @maps_dumped || !defined?($data_mapinfos) || !$data_mapinfos
    @maps_dumped = true
    pairs = []
    $data_mapinfos.keys.sort.each do |id|
      info = $data_mapinfos[id]
      next unless info
      pairs << "[#{id},\"#{esc(info.name)}\"]"
    end
    File.open(MAPS_PATH, "wb") { |f| f.write("[#{pairs.join(',')}]") }
  rescue => _e
  end

  def self.dump_passable
    return unless defined?($game_map) && $game_map
    mid = $game_map.map_id
    return if mid == @last_map_id
    @last_map_id = mid
    w = $game_map.width
    h = $game_map.height
    grid = String.new
    (0...h).each do |y|
      (0...w).each do |x|
        p_ok = $game_map.passable?(x, y, 2) || $game_map.passable?(x, y, 4) ||
               $game_map.passable?(x, y, 6) || $game_map.passable?(x, y, 8)
        grid << (p_ok ? "1" : "0")
      end
    end
    json = "{\"map_id\":#{mid},\"w\":#{w},\"h\":#{h},\"grid\":\"#{grid}\"}"
    File.open(PASSABLE_PATH, "wb") { |f| f.write(json) }
  rescue => _e
  end

  def self.dump_state
    in_map = (defined?(SceneManager) && SceneManager.scene_is?(Scene_Map)) ? true : false
    has_map = defined?($game_map) && $game_map && defined?($game_player) && $game_player
    unless has_map
      File.open(STATE_PATH, "wb") { |f| f.write("{\"in_map\":false,\"speed\":#{@speed}}") }
      return
    end
    dump_maps_once
    dump_passable

    mid = $game_map.map_id
    mname = (defined?($data_mapinfos) && $data_mapinfos && $data_mapinfos[mid]) ? $data_mapinfos[mid].name : ""
    evs = []
    if $game_map.events
      $game_map.events.each do |id, ev|
        next unless ev
        erased = ev.instance_variable_get(:@erased) ? 1 : 0
        next if erased == 1
        ex = ev.x
        ey = ev.y
        ev_obj = ev.instance_variable_get(:@event)
        ename = ev_obj ? ev_obj.name.to_s : ""
        # Classify event type for minimap coloring: 1=boss/enemy, 2=chest/item, 3=transfer/door, 0=normal
        etype = 0
        if ename =~ /boss|敵|enemy|戦|モンスター/i
          etype = 1
        elsif ename =~ /宝|箱|chest|item|ソウルの/i
          etype = 2
        elsif ename =~ /移動|扉|door|ワープ|出|入/i
          etype = 3
        end
        evs << "[#{id},#{ex},#{ey},#{etype},\"#{esc(ename)}\"]"
      end
    end

    gold = (defined?($game_party) && $game_party) ? $game_party.gold : 0
    leader = (defined?($game_party) && $game_party) ? $game_party.leader : nil
    lv  = leader ? leader.level : 0
    hp  = leader ? leader.hp : 0
    mhp = leader ? leader.mhp : 0
    mp  = leader ? leader.mp : 0
    mmp = leader ? leader.mmp : 0
    through = $game_player.through ? "true" : "false"

    json = "{" \
      "\"in_map\":#{in_map}," \
      "\"map_id\":#{mid},\"map_name\":\"#{esc(mname)}\"," \
      "\"w\":#{$game_map.width},\"h\":#{$game_map.height}," \
      "\"px\":#{$game_player.x},\"py\":#{$game_player.y},\"pdir\":#{$game_player.direction}," \
      "\"gold\":#{gold},\"lv\":#{lv},\"hp\":#{hp},\"mhp\":#{mhp},\"mp\":#{mp},\"mmp\":#{mmp}," \
      "\"through\":#{through},\"god\":#{@god_mode},\"no_enc\":#{@no_enc},\"speed\":#{@speed}," \
      "\"events\":[#{evs.join(',')}]}"
    File.open(STATE_PATH, "wb") { |f| f.write(json) }
  rescue => _e
  end

  def self.process_cmd
    return unless File.exist?(CMD_PATH)
    raw = File.binread(CMD_PATH).force_encoding("UTF-8")
    File.delete(CMD_PATH) rescue nil
    cmd = raw.strip
    return if cmd.empty?
    res = "ok"
    if cmd == "heal"
      $game_party.members.each { |a| a.recover_all } if defined?($game_party) && $game_party
      res = "healed"
    elsif cmd.start_with?("god:")
      @god_mode = (cmd.split(":", 2)[1] == "1")
      res = "god=#{@god_mode}"
    elsif cmd.start_with?("through:")
      val = (cmd.split(":", 2)[1] == "1")
      $game_player.through = val if defined?($game_player) && $game_player
      res = "through=#{val}"
    elsif cmd.start_with?("no_enc:")
      @no_enc = (cmd.split(":", 2)[1] == "1")
      res = "no_enc=#{@no_enc}"
    elsif cmd.start_with?("speed:")
      sp = cmd.split(":", 2)[1].to_i
      sp = 1 if sp < 1
      sp = 4 if sp > 4
      @speed = sp
      Graphics.frame_rate = 60 * @speed
      res = "speed=#{@speed}"
    elsif cmd.start_with?("gold:")
      delta = cmd.split(":", 2)[1].to_i
      $game_party.gain_gold(delta) if defined?($game_party) && $game_party
      res = "gold=#{$game_party ? $game_party.gold : 0}"
    elsif cmd.start_with?("lv:")
      delta = cmd.split(":", 2)[1].to_i
      if defined?($game_party) && $game_party && $game_party.leader
        a = $game_party.leader
        a.change_level(a.level + delta, false)
        res = "lv=#{a.level}"
      end
    elsif cmd.start_with?("tp:")
      parts = cmd.split(":", 2)[1].split(",").map(&:to_i)
      if parts.size >= 1 && defined?($game_player) && $game_player
        mid = parts[0]
        tx = parts[1] || 1
        ty = parts[2] || 1
        $game_player.reserve_transfer(mid, tx, ty, 2)
        res = "tp=#{mid},#{tx},#{ty}"
      end
    elsif cmd.start_with?("resize:")
      parts = cmd.split(":", 2)[1].split(",").map(&:to_i)
      if parts.size == 2 && parts[0] >= 320 && parts[1] >= 240 && parts[0] <= 3840 && parts[1] <= 2160
        nw, nh = parts[0], parts[1]
        Graphics.resize_screen(nw, nh)
        # Update active Scene_Map spriteset viewports & recenter camera so map expands cleanly
        if defined?(SceneManager) && SceneManager.scene && SceneManager.scene.respond_to?(:instance_variable_get)
          ss = SceneManager.scene.instance_variable_get(:@spriteset)
          if ss
            [:@viewport1, :@viewport2, :@viewport3].each do |vp_sym|
              vp = ss.instance_variable_get(vp_sym)
              vp.rect.set(0, 0, nw, nh) if vp && vp.respond_to?(:rect) && !vp.disposed?
            end
          end
        end
        if defined?($game_player) && $game_player && defined?($game_map) && $game_map
          $game_player.center($game_player.x, $game_player.y)
        end
        res = "resized=#{nw}x#{nh}"
      end
    elsif cmd.start_with?("eval:")
      code = cmd.split(":", 2)[1]
      out = eval(code, TOPLEVEL_BINDING)
      res = out.to_s.encode("UTF-8", invalid: :replace, undef: :replace, replace: "?")
    end
    File.open(RES_PATH, "wb") { |f| f.write(res) }
    dump_state
  rescue => e
    File.open(RES_PATH, "wb") { |f| f.write("ERR: #{e.class}: #{e.message}") } rescue nil
  end

  def self.on_frame
    @tick += 1
    process_cmd
    if @god_mode && defined?($game_party) && $game_party
      $game_party.members.each do |a|
        a.hp = a.mhp if a.hp < a.mhp
        a.mp = a.mmp if a.mp < a.mmp
      end
    end
    if @no_enc && defined?($game_player) && $game_player
      $game_player.instance_variable_set(:@encounter_count, 9999)
    end
    dump_state if (@tick % 6) == 0
  rescue => _e
  end
end

class << Graphics
  unless method_defined?(:urge_bridge_orig_update)
    alias urge_bridge_orig_update update
    def update
      urge_bridge_orig_update
      URGEWebBridge.on_frame
    end
  end
end
RUBY

path = ARGV[0] or abort("Usage: ruby #{$0} <Data/Scripts.rvdata2>")
scripts = Marshal.load(File.binread(path))
scripts.reject! { |entry| entry[1].to_s == BRIDGE_NAME }

# Insert right before Main (or at the end if Main not found)
main_idx = scripts.rindex { |entry| entry[1].to_s.strip.downcase == "main" }
entry = [999999, BRIDGE_NAME, Zlib::Deflate.deflate(BRIDGE_CODE)]
if main_idx
  scripts.insert(main_idx, entry)
else
  scripts.push(entry)
end

File.binwrite(path, Marshal.dump(scripts))
puts "[bridge] injected #{BRIDGE_NAME} into #{path} (total scripts: #{scripts.size})"
