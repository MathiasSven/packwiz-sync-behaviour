## Observed Behaviour

```mermaid
---
config:
  theme: base
  look: neo
  themeVariables:
    primaryTextColor: black
    primaryBorderColor: "#ab47bd"
    secondaryColor: white
    secondaryBorderColor: "#ab47bd"
    tertiaryColor: white
    lineColor: "#185FA5"
    fontSize: 16px
    fontFamily: Georgia
    background: white
    primaryColor: "#d285dfff"
  themeCSS: "
    .edgeLabel p {
        border-radius: 5px;
        padding: 2px;
    }
    .root.root .clusters {
        transform: translateY(-10px);
    }
    p.sub {
        font-size: 12px;
    }
  "
---
stateDiagram-v2
    classDef stroke
        stroke-width:1.75px
    classDef condition
        fill:#B4D7F0,stroke:#185FA5
    classDef outcome
        fill:#A0E1C8,stroke:#0F6E56
    classDef deleted
        fill:#F0C3C3,stroke:#A32D2D
 
    class
        RemoteOnly,
        RemoteEqClient,
        RemoteUpdated,
        ClientExistsBeforePull,
        ClientModified_RemoteUnchanged,
        BothChanged,
        RemoteDeleted_ClientUnchanged,
        RemoteDeleted_ClientModified,
        RemoteDeleted_PreserveModified,
        ClientDeleted_RemoteHas,
        ClientDeleted_RemoteHasPreserve,
        DeletedThenRecreated condition stroke
 
    class
        ClientGetsFile,
        NoChange,
        ClientUpdated,
        ClientOverwritten,
        ClientKept,
        ClientWins,
        ClientWins2,
        RemoteWins,
        FileRestored,
        FileRestored2,
        ClientFileSurvives outcome stroke
 
    class
        FileDeleted,
        FileDeleted2,
        FileDeleted3 deleted stroke
 
    direction LR
    state "Basic sync" as BasicSync {
        direction TB
        RemoteOnly: Remote only<p class="sub">not yet on client</p>
        RemoteEqClient: Remote = client<p class="sub">in sync</p>
        RemoteUpdated: Remote changed<p class="sub">client unchanged</p>
        ClientExistsBeforePull: Client file exists<p class="sub">remote starts tracking it</p>
 
        RemoteOnly --> ClientGetsFile : pull
        RemoteEqClient --> NoChange : pull
        RemoteUpdated --> ClientUpdated : pull
 
        state if_preserve_exists <<choice>>
        ClientExistsBeforePull --> if_preserve_exists : pull
        if_preserve_exists --> ClientOverwritten : no preserve
        if_preserve_exists --> ClientWins2 : preserve
 
        ClientGetsFile: Client gets file
        NoChange: No change
        ClientUpdated: Client updated
        ClientOverwritten: Client overwritten<p class="sub">remote version applied</p>
        ClientWins2: Client file kept<p class="sub">existing file preserved</p>
    }
 
    state "Client has locally modified the file" as ClientMod {
        direction TB
        ClientModified_RemoteUnchanged: Client modified<p class="sub">remote unchanged</p>
        BothChanged: Both changed
 
        ClientModified_RemoteUnchanged --> ClientKept : pull
        state if_preserve <<choice>>
        BothChanged --> if_preserve : pull
        if_preserve --> ClientWins : preserve
        if_preserve --> RemoteWins : no preserve
 
        ClientKept: Client kept<p class="sub">local edits preserved</p>
        ClientWins: Client wins<p class="sub">pull doesn't overwrite</p>
        RemoteWins: Remote wins<p class="sub">client overwritten</p>
    }
 
    state "Deletions" as Deletions {
        direction TB
 
        state "Remote deletes" as RemoteDeletes {
            direction TB
            RemoteDeleted_ClientUnchanged: Remote deleted<p class="sub">client unchanged</p>
            RemoteDeleted_ClientModified: Remote deleted<p class="sub">client modified</p>
            RemoteDeleted_PreserveModified: Remote deleted<p class="sub">preserve + client modified</p>
 
            RemoteDeleted_ClientUnchanged --> FileDeleted : pull
            RemoteDeleted_ClientModified --> FileDeleted2 : pull
            RemoteDeleted_PreserveModified --> FileDeleted3 : pull
 
            FileDeleted: File deleted
            FileDeleted2: File deleted<p class="sub">client edits don't block removal</p>
            FileDeleted3: File deleted<p class="sub">preserve doesn't protect from deletion</p>
        }
 
        state "Client deletes" as ClientDeletes {
            direction TB
            ClientDeleted_RemoteHas: Client deleted<p class="sub">remote still has it</p>
            ClientDeleted_RemoteHasPreserve: Client deleted<p class="sub">remote has it + preserve</p>
 
            ClientDeleted_RemoteHas --> FileRestored : pull
            ClientDeleted_RemoteHasPreserve --> FileRestored2 : pull
 
            FileRestored: File restored<p class="sub">remote always wins</p>
            FileRestored2: File restored<p class="sub">preserve doesn't protect from restore</p>
        }
 
        state "Client deletes then re-creates" as DeleteRecreate {
            direction TB
            DeletedThenRecreated: Remote deleted, client pulled<p class="sub">then client re-created file</p>
 
            DeletedThenRecreated --> ClientFileSurvives : pull
 
            ClientFileSurvives: Client file survives<p class="sub">no longer tracked, free to keep</p>
        }
    }

```
